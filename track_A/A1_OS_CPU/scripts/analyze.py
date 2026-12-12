#!/usr/bin/env python3
"""Validate one complete run, export tidy CSVs and draw the report figures."""
import argparse
from collections import Counter
import csv
import errno
import json
import math
import os
from pathlib import Path
from statistics import median

from design import EFFECTS, GIB, MIB, MODES, SIZES_KIB, write_json


def load(path):
    return json.loads(path.read_text(encoding="utf-8"))


def require(condition, message):
    if not condition:
        raise ValueError(message)


def export(path, rows):
    tmp = path.with_suffix(".tmp")
    with tmp.open("w", newline="", encoding="utf-8") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    os.replace(tmp, path)


def quartile(values, p):
    ordered = sorted(values)
    pos = (len(ordered) - 1) * p
    lo = math.floor(pos)
    return ordered[lo] + (ordered[math.ceil(pos)] - ordered[lo]) * (pos - lo)


def read_run(out):
    config, plan = load(out / "config.json"), load(out / "plan.json")
    require(config["schema"] == 1, "Unsupported run schema")
    pair, allowed = config["pair"], set(config["allowed"])
    require(len(pair) == len(set(pair)) == 2 and set(pair) <= allowed, "Invalid CPU pair")
    blocks = config["blocks"]
    require(isinstance(blocks, int) and blocks > 0, "Invalid block count")
    cells = {(b, s, m) for b in range(1, blocks + 1) for s in SIZES_KIB for m in MODES}
    require(len(plan) == len(cells) and {(c["block"], c["set_kib"], c["mode"]) for c in plan}
            == cells, "Plan must contain each treatment once per block")
    names = {f"trial_{n:04d}.json" for n in range(1, len(plan) + 1)}
    require(names == {p.name for p in (out / "raw").glob("trial_*.json")},
            "Incomplete or unexpected raw trials. Use a complete run for the report.")
    trials, workers = [], []
    for n, c in enumerate(plan, 1):
        tag = f"trial {n}"
        a, b = pair if c["block"] % 2 else pair[::-1]
        require((c["trial"], c["cpu_a"], c["cpu_b"]) == (n, a, b), f"{tag}: plan mismatch")
        d = load(out / "raw" / f"trial_{n:04d}.json")
        require(all(d[key] == val for key, val in c.items()), f"{tag}: raw label mismatch")
        mode = c["mode"]
        targets = {"solo": [a], "packed": [a, a], "spread": [a, b], "default": [-1, -1]}[mode]
        team, wall = d["workers"], d["wall_ns"]
        require(len(team) == len(targets), f"{tag}: worker count")
        require(wall > 0 and wall == max(w["finish_ns"] for w in team), f"{tag}: makespan")
        scaled_counts = []
        for i, (w, target) in enumerate(zip(team, targets)):
            require(w["id"] == i and w["target"] == target, f"{tag}: worker assignment")
            require(w["mask_count"] == (len(allowed) if target < 0 else 1), f"{tag}: mask width")
            endpoints = {w["first_cpu"], w["last_cpu"]}
            require(endpoints <= (allowed if target < 0 else {target}), f"{tag}: CPU observations")
            require(w["bytes"] == w["passes"] * w["set_bytes"] == config["work_mib"] * MIB,
                    f"{tag}: byte count")
            require(w["set_bytes"] == c["set_kib"] * 1024 and
                    w["warm_passes"] * w["set_bytes"] == config["warm_mib"] * MIB,
                    f"{tag}: footprint or warmup")
            require(w["actual"] == w["expected"], f"{tag}: checksum")
            require(0 <= w["start_delay_ns"] < w["finish_ns"] <= wall and w["cpu_ns"] > 0,
                    f"{tag}: timing")
            for field in ("nvcsw", "nivcsw", "minflt", "majflt"):
                require(w[field] >= 0, f"{tag}: negative OS counter")
            scaled = None
            if w["perf_state"] == "ok":
                enabled, running = w["perf_enabled_ns"], w["perf_running_ns"]
                require(0 < running <= enabled and running / enabled >= 0.90, f"{tag}: PMU coverage")
                scaled = w["miss_count"] * enabled / running
                scaled_counts.append(scaled)
            workers.append({**c, **w, "scaled_misses": scaled})
        total_bytes = sum(w["bytes"] for w in team)
        gib = total_bytes / GIB
        trials.append({
            **c, "workers": len(team), "total_bytes": total_bytes, "wall_ns": wall,
            "gib_s": gib * 1e9 / wall, "cpu_equivalents": sum(w["cpu_ns"] for w in team) / wall,
            "invol_switches_per_gib": sum(w["nivcsw"] for w in team) / gib,
            "vol_switches_per_gib": sum(w["nvcsw"] for w in team) / gib,
            "minor_faults": sum(w["minflt"] for w in team), "major_faults": sum(w["majflt"] for w in team),
            "max_start_delay_pct": max(w["start_delay_ns"] for w in team) * 100 / wall,
            "misses_per_gib": sum(scaled_counts) / gib if len(scaled_counts) == len(team) else None,
        })
    return config, trials, workers


def condition_summaries(trials):
    result = []
    for size in SIZES_KIB:
        for mode in MODES:
            rows = [t for t in trials if (t["set_kib"], t["mode"]) == (size, mode)]
            rates = [t["gib_s"] for t in rows]
            misses = [t["misses_per_gib"] for t in rows if t["misses_per_gib"] is not None]
            item = dict(set_kib=size, mode=mode, n=len(rows), gib_s_median=median(rates),
                        gib_s_q1=quartile(rates, .25), gib_s_q3=quartile(rates, .75))
            for key in ("cpu_equivalents", "invol_switches_per_gib", "vol_switches_per_gib",
                        "minor_faults", "major_faults", "max_start_delay_pct"):
                item[key + "_median"] = median(t[key] for t in rows)
            item.update(pmu_n=len(misses), misses_per_gib_median=median(misses) if misses else None)
            result.append(item)
    return result


def effects(trials):
    rates = {(t["block"], t["set_kib"], t["mode"]): t["gib_s"] for t in trials}
    rows = []
    for block in sorted({t["block"] for t in trials}):
        def emit(effect, value, set_kib=None):
            rows.append(dict(block=block, effect=effect, set_kib=set_kib, ratio=value))
        gain = {}
        for size in SIZES_KIB:
            r = {m: rates[block, size, m] for m in MODES}
            gain[size] = r["spread"] / r["packed"]
            emit("spread_over_packed", gain[size], size)
            emit("spread_over_default", r["spread"] / r["default"], size)
            emit("packed_over_solo", r["packed"] / r["solo"], size)
        small, large = SIZES_KIB[0], SIZES_KIB[-1]
        emit("solo_small_over_large", rates[block, small, "solo"] / rates[block, large, "solo"])
        emit("interaction_large_over_small", gain[large] / gain[small])
    summary = []
    for effect in EFFECTS:
        subset = [r for r in rows if r["effect"] == effect]
        sizes = list(dict.fromkeys(r["set_kib"] for r in subset))
        for size in sizes:
            vals = [r["ratio"] for r in subset if r["set_kib"] == size]
            summary.append(dict(effect=effect, set_kib=size, n=len(vals),
                                median=median(vals), q1=quartile(vals, .25), q3=quartile(vals, .75),
                                blocks_below_one=sum(v < 1 for v in vals),
                                blocks_above_one=sum(v > 1 for v in vals)))
    return rows, summary


def analyze(out, plots=True):
    config, trials, workers = read_run(out)
    summary = condition_summaries(trials)
    paired, contrasts = effects(trials)
    dest = out / "processed"
    dest.mkdir(exist_ok=True)
    for name, rows in (("trials", trials), ("workers", workers), ("conditions", summary),
                       ("effects_by_block", paired), ("effects", contrasts)):
        export(dest / (name + ".csv"), rows)
    pmu_states = Counter()
    for w in workers:
        state = w["perf_state"]
        if w["perf_errno"]:
            state += "/" + errno.errorcode.get(w["perf_errno"], str(w["perf_errno"]))
        pmu_states[state] += 1
    write_json(dest / "quality.json", {
        "profile": config["profile"], "trials_validated": len(trials),
        "worker_checksums_and_masks_validated": len(workers),
        "trials_with_all_pmu_counts": sum(t["misses_per_gib"] is not None for t in trials),
        "pmu_worker_states": dict(pmu_states),
        "trial_ids_with_major_faults": [t["trial"] for t in trials if t["major_faults"]],
        "trial_ids_with_start_delay_above_5pct": [
            t["trial"] for t in trials if t["max_start_delay_pct"] > 5],
    })
    if plots:
        try:
            from figures import draw
        except ImportError as exc:
            raise SystemExit("CSVs are ready. Install python3-matplotlib, then rerun "
                             f"python3 scripts/analyze.py '{out}'. Missing dependency: {exc}")
        draw(out / "figures", config, summary, paired, contrasts)
    print(f"Validated {len(trials)} trials and {len(workers)} worker records. Tables: {dest}")


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("run_dir", type=Path)
    ap.add_argument("--no-plots", action="store_true")
    args = ap.parse_args()
    try:
        analyze(args.run_dir.resolve(), not args.no_plots)
    except (OSError, ValueError, KeyError) as exc:
        ap.exit(1, f"Analysis failed: {exc}\n")
