#!/usr/bin/env python3
"""Compile, test, run isolated benchmark jobs and save restartable raw data."""
import argparse
import datetime
import hashlib
import json
import os
from pathlib import Path
import platform
import random
import subprocess
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]
# (filter, nominal bits/key or fingerprint bits, Bloom probes, design target %)
SPECS = [
    ("Bloom", 7, 4, 5), ("Bloom", 11, 7, 1), ("Bloom", 17, 10, .1),
    ("XOR", 5, 0, 5), ("XOR", 7, 0, 1), ("XOR", 10, 0, .1),
    ("Cuckoo", 8, 0, 5), ("Cuckoo", 10, 0, 1), ("Cuckoo", 13, 0, .1),
    ("XOR", 8, 0, None), ("XOR", 12, 0, None), ("XOR", 16, 0, None),
    ("Cuckoo", 12, 0, None), ("Cuckoo", 16, 0, None),
]

def plan(c):
    jobs = []
    for trial in range(1, c["trials"] + 1):
        chunk = []
        seed = c["seed"] + 104729 * trial
        for kind, param, probes, target in SPECS:
            for n in c["sizes"]:
                threads = c["max_threads"] if target == 1 else 1
                chunk.append(("main", kind, n, param, probes, 0, trial, seed, threads, target))
            if kind == "Cuckoo" or (kind == "Bloom" and target == 1):
                for load in c["loads"]:
                    chunk.append(("update", kind, c["update_capacity"], param, probes,
                                  load, trial, seed, 1, target))
        random.Random(seed).shuffle(chunk)
        jobs.extend(chunk)
    return [dict(zip(("mode","filter","n","param","probes","load","trial","seed",
                      "threads","target_pct"), j)) for j in jobs]

def command(job, c):
    args = [job[k] for k in ("mode","filter","n","param","probes","load","trial","seed")]
    args += [c["queries"],c["negatives"],c["samples"],job["threads"],c["min_ms"]]
    return [str(ROOT / "build/bench")] + list(map(str,args))

def capture(*args):
    try:
        return subprocess.check_output(args, text=True, stderr=subprocess.STDOUT).strip()
    except (OSError, subprocess.SubprocessError):
        return "unavailable"

def save(path, obj):
    path.write_text(json.dumps(obj, indent=2)+"\n")

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--profile", choices=["full","smoke"], default="smoke")
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--notes", default="", help="power mode, background apps, unusual conditions")
    parser.add_argument("--resume", action="store_true")
    parser.add_argument("--plan", action="store_true", help="print counts, no build or run")
    parser.add_argument("--no-analysis", action="store_true")
    args=parser.parse_args()
    c=json.loads((ROOT / "config" / (args.profile+".json")).read_text())
    assert c["max_threads"] in (1,2,4,8) and c["trials"]>=1
    jobs=plan(c)
    print(f"{args.profile}: {len(jobs)} jobs, {c['trials']} trials, "
          f"{sum(j['mode']=='main' for j in jobs)} builds, "
          f"{sum(j['mode']=='update' for j in jobs)} updates", flush=True)
    if args.plan:
        return
    out=args.out.resolve()
    if out.exists() and not args.resume:
        sys.exit("Output already exists. Choose a new directory or pass --resume.")
    if args.resume and not (out/"manifest.json").is_file():
        sys.exit("No run manifest here. Choose a new output directory.")
    if not args.no_analysis:
        import matplotlib, docx  # fail before benchmarking if dependencies are absent
    if str(ROOT).startswith("/mnt/"):
        print("Tip: move the project into your WSL home directory for local file I/O.")
    os.environ.update(OMP_DYNAMIC="FALSE", OMP_WAIT_POLICY="PASSIVE", LC_ALL="C")
    subprocess.run(["make","-B","all","test"],cwd=ROOT,check=True)
    files=["Makefile","src/filters.hpp","src/bench.cpp","tests/check.cpp","scripts/run.py"]
    hashes={p:hashlib.sha256((ROOT/p).read_bytes()).hexdigest() for p in files}
    identity=dict(profile=args.profile,config=c,jobs=jobs,sha256=hashes,
                  compiler=capture(os.environ.get("CXX","g++"),"--version"),
                  flags="-std=c++17 -Wall -Wextra -Wpedantic -fopenmp -Isrc -O3 -march=native",
                  cpu=next((s.split(':',1)[1].strip() for s in Path('/proc/cpuinfo').read_text().splitlines()
                            if s.startswith('model name')), 'unknown'),
                  affinity=sorted(os.sched_getaffinity(0)),
                  omp={k:v for k,v in os.environ.items() if k.startswith(("OMP_","GOMP_"))})
    if len(identity["affinity"]) < c["max_threads"]:
        print("Warning: thread sweep exceeds guest CPU affinity. Note oversubscription.")
    if args.resume:
        if json.loads((out/"manifest.json").read_text())!=identity:
            sys.exit("Configuration, sources, compiler, CPU or affinity changed. Start a new run.")
    else:
        out.mkdir(parents=True)
        save(out/"manifest.json",identity)
    raw=out/"raw"
    raw.mkdir(exist_ok=True)
    stamp=datetime.datetime.now().astimezone()
    save(out/("host_"+stamp.strftime("%Y%m%d_%H%M%S_%f")+".json"),
         dict(start=stamp.isoformat(),os=platform.platform(),python=sys.version,
              lscpu=capture("lscpu"),memory=capture("free","-h"),distro=capture("cat","/etc/os-release"),
              notes=args.notes,command=sys.argv,windows_host="User-specified Windows 11 x64 (verify separately)"))
    start=time.monotonic()
    for i,j in enumerate(jobs,1):
        dest=raw/f"{i:04d}"
        if (dest/"rows.json").is_file():
            continue
        print(f"[{i}/{len(jobs)}] trial {j['trial']} {j['mode']} {j['filter']} "
              f"{j['param']} n={j['n']} load={j['load']}%  elapsed {time.monotonic()-start:.0f}s",flush=True)
        with tempfile.TemporaryDirectory(dir=out) as tmp:
            work=Path(tmp)
            proc=subprocess.run(command(j,c),cwd=work,stdout=subprocess.PIPE,text=True,check=True)
            rows=[json.loads(s) for s in proc.stdout.splitlines()]
            assert len(rows)==(4+j["threads"].bit_length()-1 if j["mode"]=="main" else 1)
            for r in rows:
                r.update(job=i,target_pct=j["target_pct"])
            save(work/"rows.json",rows)
            work.rename(dest)  # publish only after every check and file write succeeds
    print("Raw jobs complete:",raw,flush=True)
    if not args.no_analysis:
        subprocess.run([sys.executable,str(ROOT/"scripts/analyze.py"),str(out)],check=True)

if __name__=="__main__":
    main()
