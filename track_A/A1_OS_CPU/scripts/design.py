"""Definitions shared by the runner and the offline analysis."""
import json
import os
import random
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SIZES_KIB = (8, 128, 4096, 65536)
MODES = ("solo", "packed", "spread", "default")
EFFECTS = {
    "spread_over_packed": "Spread / packed",
    "spread_over_default": "Spread / default",
    "packed_over_solo": "Packed / solo",
    "solo_small_over_large": "Solo 8 KiB / solo 64 MiB",
    "interaction_large_over_small": "Large placement gain / small placement gain",
}
MIB = 2**20
GIB = 2**30


def write_json(path, obj):
    path = Path(path)
    temp = path.with_suffix(path.suffix + ".tmp")
    temp.write_text(json.dumps(obj, indent=2, allow_nan=False) + "\n", encoding="utf-8")
    os.replace(temp, path)


def make_plan(blocks, pair, seed):
    rng = random.Random(seed)
    plan = []
    for block in range(1, blocks + 1):
        a, b = pair if block % 2 else pair[::-1]
        cells = [(size, mode) for size in SIZES_KIB for mode in MODES]
        rng.shuffle(cells)
        for size, mode in cells:
            plan.append(dict(trial=len(plan) + 1, block=block, set_kib=size,
                             mode=mode, cpu_a=a, cpu_b=b))
    return plan
