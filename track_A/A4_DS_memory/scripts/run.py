#!/usr/bin/env python3
"""Build, verify, measure and summarize A4. All paths are relative to the project."""
import argparse
import csv
import datetime as dt
import hashlib
import itertools
import importlib.metadata
import json
import os
from pathlib import Path
import platform
import random
import shutil
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
os.chdir(ROOT)
SEED = 4320

def capture(cmd):
    try:
        return subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                              text=True, timeout=15).stdout.strip()
    except (OSError, subprocess.TimeoutExpired) as e:
        return str(e)

def cpu_order():
    # Prefer a different guest core before using a second sibling.
    groups = {}
    for cpu in sorted(os.sched_getaffinity(0)):
        path = Path(f'/sys/devices/system/cpu/cpu{cpu}/topology/thread_siblings_list')
        tag = path.read_text().strip() if path.exists() else str(cpu)
        groups.setdefault(tag, []).append(cpu)
    return [x for row in itertools.zip_longest(*groups.values()) for x in row if x is not None]

def dump(path, data):
    tmp = path.with_suffix('.tmp')
    tmp.write_text(json.dumps(data,indent=2)+'\n')
    tmp.replace(path)

def logged(path, command, timeout=300):
    print('+',' '.join(map(str,command)),flush=True)
    with path.open('w') as f:
        f.write(' '.join(map(str,command))+'\n')
        f.flush()
        try:
            result=subprocess.run(list(map(str,command)),stdout=f,stderr=subprocess.STDOUT,
                                  timeout=timeout,env=dict(os.environ,TSAN_OPTIONS='halt_on_error=1:exitcode=66'))
            return result.returncode
        except subprocess.TimeoutExpired:
            f.write('TIMEOUT\n')
            return 124

def verify(out, full, workers):
    tests=out/'tests'
    tests.mkdir(exist_ok=True)
    summary={}
    def test(label,n,rounds,ops,seed):
        rc=logged(tests/(label+'.log'),['build/stress',n,rounds,ops,seed])
        if rc: raise SystemExit(f'{label} failed or timed out. See {tests}/{label}.log')
        summary[label]=dict(threads=n,rounds=rounds,ops_per_worker_per_family=ops,seed=seed,status='PASS')
    test('randomized',workers,8 if full else 2,20000 if full else 2000,SEED)
    detector=None
    reasons=[]
    n=min(4,workers)
    rc=logged(tests/'tsan_build.log',['make','build/stress-tsan'])
    if rc: reasons.append('TSan build failed, see tsan_build.log')
    else:
        path=tests/'tsan.log'
        rc=logged(path,['build/stress-tsan',n,2,5000 if full else 500,4321])
        log=path.read_text(errors='replace')
        if rc==0 and 'PASS global' in log and 'WARNING: ThreadSanitizer' not in log:
            detector='ThreadSanitizer'
        elif ('WARNING: ThreadSanitizer' not in log and 'round=' not in log and
              any(msg in log for msg in ('unexpected memory mapping','incompatible memory layout',
                  'failed to allocate','FATAL: ThreadSanitizer: can not mmap','error while loading shared libraries',
                  'personality(old_personality','unsupported VMA range','failed to mmap','unable to mmap'))):
            reasons.append('TSan runtime unavailable: '+log.splitlines()[-1][:240])
        else:
            raise SystemExit(f'TSan reported an error or crashed. Inspect {path} before continuing.')
    if not detector:
        if shutil.which('valgrind'):
            path=tests/'helgrind.log'
            rc=logged(path,['valgrind','--tool=helgrind','--error-exitcode=66',
                          'build/stress',n,2,1000,4322],600)
            log=path.read_text(errors='replace')
            if rc==0 and 'PASS global' in log and 'ERROR SUMMARY: 0 errors' in log:
                detector='Helgrind'
            elif 'failed to start tool' in log or 'Fatal error at startup' in log:
                reasons.append('Helgrind unavailable, see helgrind.log')
            else: raise SystemExit(f'Helgrind error or timeout. Inspect {path}.')
        else: reasons.append('Valgrind executable absent')
    if not detector:
        for i in range(3):
            test('extra_'+str(i),[2,min(4,workers),workers][i],12 if full else 4,
                 30000 if full else 3000,5200+i)
    summary.update(detector=detector or 'unavailable',reasons=reasons)
    dump(tests/'summary.json',summary)
    print('Verification complete.',summary['detector'], *reasons,flush=True)

def plan(full,threads,trials,cpus):
    jobs=[]
    for trial in range(1,trials+1):
        pairs=[]
        sizes=[10000,100000,1000000] if full else [10000]
        for w in ['lookup','insert','update','mixed','hot','counter']:
            for keys in ([0] if w=='counter' else [sizes[-1]] if w=='hot' else sizes):
                for p in threads:
                    variants=['packed','padded'] if w=='counter' else ['global','striped']
                    ops=(10000000 if full else 250000) if w=='counter' else (1000000 if full else 50000)
                    pair=[dict(trial=trial,workload=w,keys=keys,threads=p,design=d,
                               requested_ops=ops,seed=SEED+trial,cpus=','.join(map(str,cpus[:p])))
                          for d in variants]
                    pairs.append(pair)
        rng=random.Random(SEED+trial)
        rng.shuffle(pairs)
        for pair in pairs:
            if rng.randrange(2): pair.reverse()
            jobs.extend(pair)
    return jobs

def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--profile',choices=['smoke','full'],default='smoke')
    ap.add_argument('--out',type=Path,required=True)
    ap.add_argument('--trials',type=int)
    ap.add_argument('--resume',action='store_true')
    ap.add_argument('--notes',default='',help='Power plan, AC status, background load, WSL settings')
    a=ap.parse_args()
    full=a.profile=='full'
    cpus=cpu_order()
    if not cpus: ap.error('no CPU available')
    limit=min(len(cpus),16 if full else 2)
    threads=sorted({p for p in [1,2,4,6,8,12,16,limit] if p<=limit})
    trials=a.trials if a.trials is not None else (5 if full else 2)
    if trials<1: ap.error('trials must be positive')
    out=a.out
    if not a.resume and out.exists(): ap.error('output exists. Choose a new directory or use --resume')
    if a.resume and not (out/'metadata.json').exists(): ap.error('no run to resume')
    out.mkdir(parents=True,exist_ok=True)
    subprocess.run(['make','all'],check=True)
    jobs=plan(full,threads,trials,cpus)
    files=[p for folder in ['src','tests','scripts'] for p in Path(folder).glob('*')
           if p.is_file()]+[Path('Makefile'),Path('build/bench')]
    packages={lib:importlib.metadata.version(lib) for lib in ['matplotlib','numpy','python-docx']}
    meta=dict(packages=packages,cpu_model=next((line for line in capture(['lscpu']).splitlines() if 'Model name:' in line),''),profile=a.profile,threads=threads,trials=trials,cpu_order=cpus,
              kernel=platform.release(),platform=platform.platform(),python=sys.version,
              compiler=capture([os.getenv('CXX','g++'),'--version']),lscpu=capture(['lscpu']),
              perf_event_paranoid=capture(['cat','/proc/sys/kernel/perf_event_paranoid']),
              cpu_quota=capture(['cat','/sys/fs/cgroup/cpu.max']),notes=a.notes,
              intended_host='AMD Ryzen 5 PRO 7530U with Radeon Graphics, Windows 11 x64, WSL',
              hashes={str(p):hashlib.sha256(p.read_bytes()).hexdigest() for p in files},
              started=dt.datetime.now().astimezone().isoformat(),planned=len(jobs))
    raw=out/'raw.csv'
    done=0
    if a.resume:
        old=json.loads((out/'metadata.json').read_text())
        for key in ('profile','threads','trials','cpu_order','kernel','compiler','hashes','cpu_model'):
            if meta.get(key)!=old.get(key): ap.error(f'changed {key}, use a new run')
        if json.loads((out/'plan.json').read_text())!=jobs: ap.error('different plan')
        if raw.exists():
            with raw.open() as f:
                for row in csv.DictReader(f):
                    if done>=len(jobs) or any(row[k]!=str(v) for k,v in jobs[done].items()) or not row.get('wall_timestamp'):
                        ap.error('raw file damaged or out of order, use a fresh directory')
                    done+=1
        meta=old
        meta.setdefault('resumes',[]).append(dict(after=done,at=time.time(),notes=a.notes))
    else:
        dump(out/'plan.json',jobs)
    dump(out/'metadata.json',meta)
    print(f'{len(jobs)} trials across {threads} threads. {done} already complete.',flush=True)
    if limit<2: print('WARNING: expose more WSL CPUs for scaling. Tests will oversubscribe.',flush=True)
    if not (out/'tests/summary.json').exists():
        verify(out,full,max(2,min(limit,12)))
    with raw.open('a',newline='') as f:
        writer=None
        for index,j in enumerate(jobs[done:],done+1):
            args=['build/bench']+[str(j[k]) for k in ['design','workload','keys','requested_ops','seed','cpus']]
            data=json.loads(subprocess.check_output(args,text=True,timeout=240))
            row={**j,**data,'wall_timestamp':dt.datetime.now().astimezone().isoformat()}
            if writer is None:
                writer=csv.DictWriter(f,fieldnames=row.keys())
                if f.tell()==0: writer.writeheader()
            writer.writerow(row)
            f.flush()
            print(f"[{index}/{len(jobs)}] {j['workload']} {j['design']} N={j['keys']} p={j['threads']} rep={j['trial']}",flush=True)
    subprocess.run([sys.executable,'scripts/analyze.py',str(out)],check=True)
    print('Done.',out)
if __name__=='__main__': main()
