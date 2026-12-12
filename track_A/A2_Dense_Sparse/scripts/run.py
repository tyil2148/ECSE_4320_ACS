#!/usr/bin/env python3
"""Run randomized, paired trials. Each completed measurement is resumable."""
import argparse
import collections
import csv
import dataclasses
import fcntl
import hashlib
import json
import os
from pathlib import Path
import platform
import random
import subprocess
import sys
from datetime import datetime, timezone

ROOT = Path(__file__).resolve().parents[1]
BIN = ROOT / 'build/bench'


@dataclasses.dataclass(frozen=True)
class Case:
    m: int
    k: int
    n: int
    density: float
    pattern: str
    fmt: str
    mode: str
    threads: int
    layout: str
    tile: int


def plan(profile, nt):
    cases = collections.defaultdict(set)
    top = max(nt)
    small = profile == 'smoke'
    shapes = [(24,24,24),(31,19,27)] if small else [(384,384,384),(768,256,128)]
    densities = [.01,.5,1.] if small else [.001,.003,.01,.03,.05,.1,.2,.3,.4,.5,.65,.8,1.]
    def add(group, dims, d=.05, pat='random', fmt='dense', mode='simd', t=top, layout='row', tile=64):
        cases[Case(*dims,d,pat,fmt,mode,t,layout,tile)].add(group)
    for dims in shapes:
        for density in densities:
            for pat in ['random','band']:
                for fmt in ['dense','csr']:
                    add('density',dims,density,pat,fmt)
                add('conversion',dims,density,pat,'convert','scalar',1,tile=0)
    for dims in [shapes[0],(13,17,15) if small else (16,16,16)]:
        for fmt in ['dense','csr']:
            for t in nt:
                for mode in ['scalar','simd']:
                    add('speed',dims,fmt=fmt,t=t,mode=mode)
    for m in ([8,64,256] if small else [8,32,128,512,2048,8192,32768,131072]):
        for fmt in ['dense','csr']:
            add('cache',(m,64,64),fmt=fmt,t=1)
    for fmt in ['dense','csr']:
        for layout in ['row','col']:
            add('layout',shapes[1],fmt=fmt,mode='scalar',t=1,layout=layout)
        for tile in [0,16,64,256]:
            add('tile',shapes[0],fmt=fmt,tile=tile)
    return [(c,sorted(groups)) for c,groups in cases.items()]


def proc_info():
    return [dict(line.split(':',1) for line in block.splitlines() if ':' in line)
            for block in Path('/proc/cpuinfo').read_text().replace('\t','').split('\n\n') if block.strip()]


def cpu_selection(info, limit, override):
    allowed = sorted(os.sched_getaffinity(0))
    if override:
        ids = [int(x) for x in override.split(',')]
        if len(set(ids)) != len(ids) or not set(ids)<=set(allowed) or not ids:
            raise SystemExit('CPU list must contain distinct allowed Linux CPU IDs.')
        return ids[:limit], 'operator-supplied logical CPU IDs'
    records = {int(row['processor']):row for row in info}
    chosen, seen = [], set()
    for cpu in allowed:
        row = records.get(cpu,{})
        core = (row.get('physical id'),row.get('core id'))
        if None in core:
            return allowed[:limit], 'topology unavailable; first allowed logical CPUs'
        if core not in seen:
            chosen.append(cpu)
            seen.add(core)
    return chosen[:limit], 'one allowed logical CPU per guest-reported package/core'


def command(args):
    p = subprocess.run(args,cwd=ROOT,text=True,stdout=subprocess.PIPE,stderr=subprocess.STDOUT)
    return p.stdout.strip() if not p.returncode else 'unavailable'


def atomic_json(path, data):
    tmp = path.with_suffix('.tmp')
    tmp.write_text(json.dumps(data,indent=2)+'\n')
    tmp.replace(path)


def source_hash():
    h = hashlib.sha256()
    for p in sorted([*ROOT.glob('src/*'),ROOT/'Makefile',*ROOT.glob('scripts/*.py')]):
        h.update(p.name.encode())
        h.update(p.read_bytes())
    return h.hexdigest()


def export(out, records):
    for name, rows in [('raw.csv',[r for r in records if r['kind']=='case']),
                       ('bandwidth.csv',[r for r in records if r['kind']=='bw'])]:
        tmp = out/(name+'.tmp')
        with tmp.open('w',newline='') as f:
            w = csv.DictWriter(f,fieldnames=rows[0].keys())
            w.writeheader()
            w.writerows(rows)
        tmp.replace(out/name)


def run(args):
    if platform.system() != 'Linux':
        raise SystemExit('Run in an x86-64 Linux or WSL terminal.')
    info = proc_info()
    if not {'avx2','fma'} <= set(info[0].get('flags','').split()):
        raise SystemExit('AVX2 and FMA must be exposed to Linux.')
    ids, policy = cpu_selection(info,args.cores,args.cpu_list)
    counts = sorted({t for t in (1,2,4,len(ids)) if t<=len(ids)})
    trials = args.trials or (2 if args.profile=='smoke' else 5)
    ms = args.ms if args.ms is not None else (3 if args.profile=='smoke' else 40)
    cases = plan(args.profile,counts)
    print(f'{len(cases)} matrix configurations + {len(counts)} bandwidth settings; '
          f'{trials} trials; threads {counts}; CPUs {ids}.',flush=True)
    if args.plan_only:
        return
    subprocess.run(['make','all'],cwd=ROOT,check=True)
    out = args.out.resolve()
    out.mkdir(parents=True,exist_ok=True)
    with (out/'.run.lock').open('a') as lock:
        try:
            fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except BlockingIOError:
            raise SystemExit('This output directory already has an active run.')
        matrix_plan=[dict(**dataclasses.asdict(c),groups=groups) for c,groups in cases]
        config = dict(profile=args.profile,trials=trials,ms=ms,seed=args.seed,base_ghz=args.base_ghz,
                      cores_requested=args.cores,cpus=ids,counts=counts,placement=policy,
                      triad_mib_per_array=32,source_sha256=source_hash(),
                      binary_sha256=hashlib.sha256(BIN.read_bytes()).hexdigest(),
                      cpu_model=info[0].get('model name','').strip(),kernel=platform.release(),
                      note=args.note,plan=matrix_plan)
        manifest = out/'manifest.json'
        if manifest.exists():
            if json.loads(manifest.read_text())['config']!=config:
                raise SystemExit('Run settings, code/build, host, or notes changed. Choose a fresh --out.')
        else:
            if set(out.iterdir())-{out/'.run.lock'}:
                raise SystemExit('New run requires an empty output directory.')
            atomic_json(manifest,dict(config=config,utc_start=datetime.now(timezone.utc).isoformat(),
                        platform=platform.platform(),python=sys.version,compiler=command(['g++','--version']),
                        os_release=Path('/etc/os-release').read_text() if Path('/etc/os-release').exists() else '',
                        python_packages=command([sys.executable,'-m','pip','freeze']),
                        git_head=command(['git','rev-parse','HEAD']),git_status=command(['git','status','--short']),
                        lscpu=command(['lscpu']),uname=command(['uname','-a'])))
        rawdir=out/'trials'
        rawdir.mkdir(exist_ok=True)
        env=dict(os.environ,OMP_DYNAMIC='FALSE',OMP_PROC_BIND='close',
                 OMP_PLACES=','.join('{%d}'%i for i in ids),OMP_THREAD_LIMIT=str(max(counts)))
        env.pop('GOMP_CPU_AFFINITY',None)
        placements={}
        for t in counts:
            result=subprocess.check_output([str(BIN),'placement',str(t)],text=True,env=env)
            actual=[int(x) for x in result.strip().split(',')]
            if actual!=ids[:t]:
                raise SystemExit(f'OpenMP placement check failed: requested {ids[:t]}, observed {actual}. '
                                 'Check allowed CPU IDs and OpenMP support in the guest.')
            placements[t]=actual
        atomic_json(out/'placement.json',placements)
        # Tests request three workers, even when the measurement uses one core.
        testenv=dict(env,OMP_THREAD_LIMIT='3')
        testlog = subprocess.check_output([str(BIN),'test'],env=testenv,text=True)
        (out/'validation.txt').write_text(testlog)
        print(testlog.strip(),flush=True)
        completed=[]
        for trial in range(1,trials+1):
            jobs=[('case',i) for i in range(len(cases))]+[('bw',t) for t in counts]
            random.Random(args.seed+trial*1009).shuffle(jobs)
            for order,(kind,idx) in enumerate(jobs,1):
                path=rawdir/f'{trial:02}-{kind}-{idx:04}.json'
                if path.exists():
                    completed.append(json.loads(path.read_text()))
                    continue
                seed=args.seed+trial-1
                row=dict(kind=kind,trial=trial,order=order,seed=seed)
                if kind=='case':
                    c,groups=cases[idx]
                    argv=['case',c.m,c.k,c.n,c.density,c.pattern,c.fmt,c.mode,c.threads,c.layout,c.tile,seed,ms]
                    row.update(dataclasses.asdict(c),groups='+'.join(groups))
                else:
                    argv=['bw',idx,32,ms]
                    row.update(threads=idx,mib_per_array=32)
                vals=subprocess.check_output([str(BIN),*map(str,argv)],text=True,env=env).strip().split(',')
                if kind=='case':
                    nnz,active,sec,reps,err=vals
                    row.update(nnz=int(nnz),active_rows_b=int(active),seconds=float(sec),reps=int(reps),
                               max_sample_abs_error=float(err))
                else:
                    sec,reps,gbps=vals
                    row.update(seconds=float(sec),reps=int(reps),gbps=float(gbps))
                atomic_json(path,row)
                completed.append(row)
                if order%20==0 or order==len(jobs):
                    print(f'Trial {trial}/{trials}, {order}/{len(jobs)} completed',flush=True)
        export(out,completed)
        print(f'Raw tables ready in {out}',flush=True)
    subprocess.run([sys.executable,str(ROOT/'scripts/analyze.py'),str(out)],check=True)


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--profile',choices=['smoke','full'],default='full')
    p.add_argument('--out',type=Path,default=Path('results/full_01'))
    p.add_argument('--cores',type=int,default=6,help='maximum guest cores, capped by allowed affinity')
    p.add_argument('--cpu-list',help='optional ordered comma-separated Linux CPU IDs')
    p.add_argument('--ms',type=float,help='minimum accumulated kernel time per trial')
    p.add_argument('--trials',type=int)
    p.add_argument('--seed',type=int,default=7530)
    p.add_argument('--base-ghz',type=float,default=2.0)
    p.add_argument('--note',default='',help='record Windows power mode, AC status and background load')
    p.add_argument('--plan-only',action='store_true')
    a=p.parse_args()
    if not (1<=a.cores<=256 and (a.trials is None or 1<=a.trials<=200)
            and (a.ms is None or 0<a.ms<=60000) and 0<a.base_ghz<20 and 0<=a.seed<=1999999700):
        p.error('invalid cores, trials, duration, base clock, or seed')
    run(a)
