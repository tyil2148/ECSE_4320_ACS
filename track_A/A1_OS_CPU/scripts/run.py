#!/usr/bin/env python3
"""Build on the guest, validate, then run one randomized, blocked experiment."""
import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import shlex
import subprocess
import sys

from design import ROOT, make_plan, write_json
from environment import choose_pair, live_state, metadata, sha, topology


def timestamp():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def build(out):
    target = out / "build"
    target.mkdir()
    cc = shlex.split(os.environ.get("CC", "gcc"))
    # Ask make for the project's flags, avoiding an independent copy here.
    flags = shlex.split(subprocess.check_output(["make", "-s", "print-flags"], cwd=ROOT, text=True))
    binary = target / "bench"
    cmd = cc + flags + ["src/bench.c", "src/scan.c", "-o", str(binary)]
    result = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True)
    log = shlex.join(cmd) + "\n" + result.stdout + result.stderr
    (out / "build.log").write_text(log, encoding="utf-8")
    result.check_returncode()
    test = subprocess.run([str(binary), "--self-test"], capture_output=True, text=True)
    (out / "selftest.txt").write_text(test.stdout + test.stderr, encoding="utf-8")
    test.check_returncode()
    return binary


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--profile", choices=("smoke", "full"), required=True)
    ap.add_argument("--out", type=Path, required=True, help="new run directory")
    ap.add_argument("--seed", type=int, default=7530)
    ap.add_argument("--cpus", type=int, nargs=2, metavar=("A", "B"))
    ap.add_argument("--notes", default="", help="AC state, Windows power mode, other workloads, etc.")
    args = ap.parse_args()
    allowed = sorted(os.sched_getaffinity(0))
    if max(allowed) >= 1024:
        ap.error("This x64 laptop build supports guest CPU IDs 0 to 1023.")
    rows = [topology(c) for c in allowed]
    try:
        pair, reason = choose_pair(allowed, rows, args.cpus)
    except ValueError as exc:
        ap.error(str(exc))
    blocks, work = (2, 128) if args.profile == "smoke" else (8, 8192)
    out = args.out.resolve()
    try:
        out.mkdir(parents=True, exist_ok=False)
    except FileExistsError:
        ap.error(f"{out} already exists. Use a new run name.")
    raw = out / "raw"
    raw.mkdir()
    config = dict(schema=1, profile=args.profile, seed=args.seed, blocks=blocks, work_mib=work,
                  warm_mib=128, allowed=allowed, pair=pair, selection=reason, notes=args.notes)
    write_json(out / "config.json", config)
    plan = make_plan(blocks, pair, args.seed)
    write_json(out / "plan.json", plan)
    state = dict(started=timestamp(), phase="build", completed=0, total=len(plan))
    write_json(out / "status.json", state)
    print(f"{args.profile}: {len(plan)} trials, CPUs {pair}, {reason}. Output: {out}", flush=True)
    try:
        env = metadata(rows, pair)
        write_json(out / "environment.json", env)
        binary = build(out)
        env["binary_sha256"] = sha(binary)
        write_json(out / "environment.json", env)
        state["phase"] = "measuring"
        for cell in plan:
            cmd = [str(binary), cell["mode"], str(cell["set_kib"]), str(work), "128",
                   str(cell["cpu_a"]), str(cell["cpu_b"])]
            result = subprocess.run(cmd, capture_output=True, text=True, timeout=180)
            if result.returncode:
                raise RuntimeError(f"{shlex.join(cmd)}\n{result.stderr or result.stdout}")
            record = dict(**cell, **json.loads(result.stdout))
            write_json(raw / f"trial_{cell['trial']:04d}.json", record)
            state["completed"] = cell["trial"]
            write_json(out / "status.json", state)
            if cell["trial"] % 16 == 0:
                print(f"Completed block {cell['block']}/{blocks}", flush=True)
        env["finish_state"] = live_state(pair)
        write_json(out / "environment.json", env)
        state.update(phase="measured", finished=timestamp())
        write_json(out / "status.json", state)
    except (Exception, KeyboardInterrupt) as exc:
        state.update(phase="interrupted", error=str(exc) or type(exc).__name__)
        write_json(out / "status.json", state)
        raise
    # Analysis is independently repeatable even if the plotting package is missing.
    subprocess.run([sys.executable, str(ROOT / "scripts/analyze.py"), str(out)], check=True)


if __name__ == "__main__":
    main()
