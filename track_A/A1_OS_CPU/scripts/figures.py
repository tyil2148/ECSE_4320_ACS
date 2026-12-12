"""Draw report figures from validated trial data."""
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

from design import MODES, SIZES_KIB

LABELS = {"solo": "Solo", "packed": "Packed", "spread": "Spread", "default": "Default"}
COLORS = {"solo": "#525862", "packed": "#bd5424", "spread": "#117a79", "default": "#475da6"}
MARKS = {"solo": "o", "packed": "s", "spread": "^", "default": "D"}
SIZES = ("8 KiB", "128 KiB", "4 MiB", "64 MiB")


def xaxis(ax):
    ax.set_xticks(range(4))
    ax.set_xticklabels(SIZES)
    ax.set_xlabel("Private buffer per worker")
    ax.grid(axis="y", alpha=.22)
    ax.set_axisbelow(True)


def save(fig, dest, name, config):
    if config["profile"] == "smoke":
        fig.text(.99, .005, "Smoke test", ha="right", color="#555555", fontsize=8)
    fig.savefig(dest / name, dpi=180, bbox_inches="tight")
    plt.close(fig)


def draw(dest, config, summary, paired, contrasts):
    dest.mkdir(exist_ok=True)
    plt.rcParams.update({"font.size": 10, "axes.spines.right": False, "axes.spines.top": False})
    fig, ax = plt.subplots(figsize=(7.4, 4.25), constrained_layout=True)
    for i, mode in enumerate(MODES):
        points = [r for r in summary if r["mode"] == mode]
        med = [p["gib_s_median"] for p in points]
        errors = [[p["gib_s_median"] - p["gib_s_q1"] for p in points],
                  [p["gib_s_q3"] - p["gib_s_median"] for p in points]]
        ax.errorbar([j + (i - 1.5)*.04 for j in range(4)], med, yerr=errors, capsize=3,
                    color=COLORS[mode], marker=MARKS[mode], label=LABELS[mode])
    xaxis(ax)
    ax.set_ylabel("Aggregate logical read rate (GiB/s)")
    ax.set_ylim(bottom=0)
    ax.legend(ncol=4, frameon=False)
    save(fig, dest, "bandwidth.png", config)

    fig, (left, right) = plt.subplots(1, 2, figsize=(8.7, 3.95), constrained_layout=True,
                                       gridspec_kw={"width_ratios": [1.45, 1]})
    for block in range(1, config["blocks"] + 1):
        vals = [r["ratio"] for r in paired if r["effect"] == "spread_over_packed" and r["block"] == block]
        left.plot(range(4), vals, "o-", color="#adb9bf", lw=.85, ms=3)
    med = [r["median"] for r in contrasts if r["effect"] == "spread_over_packed"]
    left.plot(range(4), med, "s-", color="#117a79", label="Block median")
    xaxis(left)
    left.legend(frameon=False)
    left.set_ylabel("Spread / packed throughput")
    values = [r["ratio"] for r in paired if r["effect"] == "interaction_large_over_small"]
    overall = next(r["median"] for r in contrasts if r["effect"] == "interaction_large_over_small")
    xs = list(range(1, len(values) + 1))
    right.scatter(xs, values, color="#475da6", zorder=3)
    right.axhline(overall, color="#475da6", label="Median")
    right.set_xticks(xs)
    right.set_xlabel("Randomized block")
    right.set_ylabel("64 MiB gain / 8 KiB gain")
    right.legend(frameon=False)
    for ax in (left, right):
        ax.axhline(1, color="#333333", ls="--", lw=.9)
    save(fig, dest, "interaction.png", config)

    fig, axes = plt.subplots(1, 2, figsize=(8.7, 3.95), constrained_layout=True)
    for ax, key, label in zip(axes, ("cpu_equivalents_median", "invol_switches_per_gib_median"),
                              ("Worker CPU seconds / wall second", "Involuntary switches / GiB")):
        for mode in MODES:
            vals = [r[key] for r in summary if r["mode"] == mode]
            ax.plot(range(len(SIZES_KIB)), vals, marker=MARKS[mode], label=LABELS[mode],
                    color=COLORS[mode])
        xaxis(ax)
        ax.set_ylabel(label)
        ax.set_ylim(bottom=0)
    axes[0].legend(frameon=False, fontsize=8, ncol=2)
    save(fig, dest, "scheduling.png", config)
