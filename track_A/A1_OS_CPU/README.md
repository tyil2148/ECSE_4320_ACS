# Advanced OS and CPU Feature Exploration

**Question.** Does spreading two workers across WSL logical CPUs give the same throughput benefit when their data fits in cache and when their private buffers exceed the laptop’s L3 capacity?

This Project A1 repository studies **Linux CPU affinity** and **working-set effects in the cache hierarchy**. The benchmark runs inside the Linux guest on the target AMD Ryzen 5 PRO 7530U laptop. All report measurements come from a full run on that machine. The editable report is in `report/A1_Report.docx`.

## Run in WSL

These commands assume a recent Ubuntu or Debian distribution on WSL 2, at least two allowed logical CPUs, and enough free guest RAM for two 64 MiB buffers plus the OS. In PowerShell, `wsl -l -v` shows the WSL generation of each distribution. Use the WSL Linux filesystem for your working copy. In Ubuntu, install the dependencies once:

```bash
sudo apt update
sudo apt install -y build-essential python3 python3-matplotlib unzip
```

For example, if the ZIP is in your Windows Downloads folder, replace `YOUR_WINDOWS_USER` below. If you already extracted it, enter the folder containing the Makefile.

```bash
unzip /mnt/c/Users/YOUR_WINDOWS_USER/Downloads/A1_Project.zip -d ~
cd ~/a1_affinity_cache
make verify
python3 scripts/run.py --profile smoke --out results/smoke_01
```

Before the full run, plug in the laptop, keep the same Windows power mode, close competing CPU-intensive work, and let the laptop settle. Check your actual conditions and replace the quoted text below with a short description. Run this command **once** for the complete dataset. It builds the binary on your machine, checks it, measures all eight blocks, validates the raw records, and generates the tables and plots.

```bash
python3 scripts/run.py --profile full --out results/full_01 --notes "Record AC or battery, Windows power mode, background work and any interruptions here"
```

Both profiles use seed 7530 and the same 16 conditions. Smoke runs two blocks with 128 MiB of timed work per worker. Use smoke to verify the installation. Full runs eight blocks and 8 GiB per worker, giving **128 measured trials** and **224 worker records**. Every trial starts a fresh process. Work amounts refer to repeated RAM reads. Each worker allocates at most 64 MiB.

To rebuild a completed run’s tables and plots without taking new measurements:

```bash
python3 scripts/analyze.py results/full_01
```

## What the experiment changes

| Placement | Workers | Allowed guest CPUs | Role |
|---|---:|---|---|
| solo | 1 | A | Working-set baseline and one-worker throughput |
| packed | 2 | Both pinned to A | Two workers time-share one logical CPU |
| spread | 2 | Worker 0 on A, worker 1 on B | Two workers can execute concurrently |
| default | 2 | Both retain the launcher's allowed mask | Comparison with the guest scheduler |

The runner chooses two allowed guest CPUs, preferring different reported cores in the same package with a shared last-level cache when topology data permits. It records the selection rule and falls back to two distinct allowed IDs. The observed affinity remains meaningful when guest topology is hidden. Guest core IDs do not establish physical host placement. The default case can use the entire original mask, which may contain more than A and B. It is a comparison with ordinary scheduling. Use spread versus packed for the controlled two-worker placement contrast.

Each worker repeatedly scans a private 64-byte-aligned buffer of 8 KiB, 128 KiB, 4 MiB, or 64 MiB. The 8 KiB buffer targets reuse in private cache. A single 64 MiB buffer exceeds the laptop’s listed 16 MB L3 capacity. At 64 MiB the two-worker footprint totals 128 MiB. Use the recorded guest cache topology and the host specifications when interpreting transitions. A footprint indicates an intended locality regime. Cache residency and DRAM traffic are inferred unless independently measured.

## Hypotheses recorded before measurement

| Question | Planned comparison | Expected trend and possible failure |
|---|---|---|
| Does placement help? | Spread / packed at 8 KiB | The ratio should exceed one if the guest can execute both workers concurrently. CPU quota, host load or shared physical resources may reduce the gain. |
| Does reuse improve read throughput? | Solo 8 KiB / solo 64 MiB, with the intermediate sizes as context | The smaller buffer should be faster. Vector reduction throughput, hardware prefetch and clock changes can soften the transition. |
| Does working-set size change the placement benefit? | Within each block, (spread / packed at 64 MiB) / (spread / packed at 8 KiB) | A ratio below one means the gain shrank for the large buffers. Two workers may still have spare memory bandwidth and yield a ratio near or above one. |
| Where does a technique fail to help? | Packed / solo at matched size; spread / default at matched size | Adding a second worker to one vCPU may leave aggregate throughput near one-worker throughput. Explicit pinning may add little when the scheduler already distributes work well. Report the observed case, including a contrary result. |

## Measurement and correctness

1. Build with the local GCC defaults specified in the Makefile. The run saves the actual command in `build.log`. The optimized scan lives in its own translation unit and link-time optimization is disabled. Its observable checksum keeps every sweep in the calculation.
2. Each worker applies its affinity before first touch. It fills its private array from a deterministic per-worker seed, calculates a reference checksum, and reads 128 MiB in whole warmup sweeps. Initialization writes and warmup reads occur outside the timed interval.
3. All workers rendezvous. The coordinator records one monotonic timestamp and releases the workers. The fixed-work makespan ends at the latest recorded worker finish. The numerator is the exact sum of bytes read by all workers. This includes scheduling delay and excludes allocation, buffer cleanup and process launch.
4. Each worker reports a modular checksum, full passes, observed CPU endpoints, mask width, thread CPU time, context-switch and page-fault deltas. The worker clock/counter samples bracket the scan closely and include a small amount of instrumentation. With successful pinning the mask has one member and both endpoints equal the requested CPU. On unrestricted threads, matching endpoints cannot establish migration history.
5. The guest also attempts `perf_event_open` for user-space generic cache misses per worker. The read includes time enabled and time running. The analysis scales a usable count by enabled / running and sums both workers only if each has at least 90% coverage. A raw failed event has a status and errno. Unavailable processed values are blank. A generic event’s precise meaning depends on the PMU.
6. Use eight separately shuffled complete blocks. The A/B assignment reverses each block so the solo and packed baselines use both chosen CPUs equally often. Data seeds, bytes per worker, warmup, compiler and access pattern remain fixed. The runner records the actual plan before the first trial.

`make verify` checks a known overflow case, zero-length input, 256 deterministic comparisons against an independently accumulated reference, noncontiguous CPU choices, randomized/balanced plans, and hand-computed interaction ratios. Every successful timing trial must also match its expected checksum. Offline analysis rejects missing trials, altered condition labels, invalid placement, inconsistent counts, or failed checksums. Two additional measurement tests verify common-wall throughput, counter scaling, the missing-counter path, and rejection of incomplete or corrupted records. All validated trials remain in the summaries.

## Reading the output

| Path below the run directory | Contents and use |
|---|---|
| `config.json`, `plan.json`, `status.json` | Profile, notes, eligible CPUs and pair, exact trial order, progress. |
| `environment.json`, `build.log`, `selftest.txt` | Host/guest observations, software versions, frequency and SMT visibility, hashes, flags and C reference checks. Read the Windows snapshot’s exit status. If interop is unavailable, manually add the Windows build, power mode, AC state and WSL generation in the report. |
| `raw/trial_*.json` | One original result per trial, including raw per-worker measurements and validation fields. |
| `processed/trials.csv`, `processed/workers.csv` | One row per trial or per worker. Join on `trial` and use `block`, `set_kib` and `mode` for treatment comparisons. |
| `processed/conditions.csv` | Median aggregate GiB/s, Q1, Q3, medians of OS diagnostics and count of trials with usable PMU data. |
| `processed/effects_by_block.csv`, `processed/effects.csv` | Within-block ratios, then medians, Q1, Q3 and direction counts across blocks. A blank `set_kib` identifies a contrast across sizes. |
| `processed/quality.json` | Validation counts, PMU availability and trial IDs with major faults or start delay above 5% of wall time. A flag invites inspection and keeps the trial in the analysis. |
| `figures/bandwidth.png` | Median logical read throughput and middle 50% of blocks for all 16 conditions. |
| `figures/interaction.png` | Spread / packed by working set and the paired large-to-small ratio for each block. Dashed line is one. |
| `figures/scheduling.png` | Median CPU seconds per wall second and involuntary switches per logical GiB. |

**Throughput.** Divide all workers’ logical bytes by 2³⁰ and then by common wall seconds. The packed and spread cases both read 16 GiB per full trial. The solo case reads 8 GiB. Mode comparisons use rates, so the numerator accounts for this difference. Adding per-worker rates would double-count overlapping or time-shared intervals.

**Interaction.** Pair the rows within each randomized block first. Define gain at size s as spread throughput / packed throughput at s. Divide the 64 MiB gain by the 8 KiB gain in the same block. Then take the median across blocks. A ratio of one is unchanged relative scaling. Report Q1–Q3 and the number of blocks on each side of one. All quartiles use linear interpolation at (n−1)p. These quartiles describe run-to-run variability.

**Scheduling evidence.** Summed thread CPU seconds divided by the common wall seconds estimates how many guest logical CPUs the workers occupied on average. Compare packed with spread. Interpret this together with involuntary switches/GiB and start delay. Guest CPU time alone cannot resolve physical-core sharing or prove a bottleneck. Read throughput is logical bandwidth. In particular, repeated small scans can exceed the machine’s DRAM bandwidth.

## Finishing the report and repository

For a personal cross-check, open one packed trial in `raw/`. Add the two workers’ `bytes`, divide by 1,073,741,824, then divide by `wall_ns / 1,000,000,000`. Match that value to `gib_s` in the corresponding `processed/trials.csv` row. For the same block, divide the spread rate by the packed rate at each endpoint size, then divide the large-buffer gain by the small-buffer gain. Check your answer against `interaction_large_over_small` in `processed/effects_by_block.csv`.

Open `report/A1_Report.docx`. Fill the bracketed fields with your run metadata, generated numbers/figures, your interpretation of a failure or null case, and the checks you personally performed. Fill every results table using only the full profile. Keep the results, figures and report in the same repository. The default ignore rules retain the full-run raw JSON, processed CSVs, plots and metadata, and exclude rebuildable binaries and smoke runs. For an existing course repository, put this folder under that checkout and review the full dataset locally with:

```bash
git add README.md Makefile .gitignore src scripts tests report results/full_01
git status --short
```

## Recovery and reproducibility

- Each run writes to a new directory. For an interrupted measurement, keep the partial raw data, record what interrupted it and start a fresh complete run under a new name, e.g. `results/full_02`. A plotting error after measurement can be recovered with `scripts/analyze.py`. Use `--no-plots` with that script for CSV-only regeneration.
- Inspect your CPU mask with `taskset -pc $$` and topology with `lscpu -e`. If an outer taskset or WSL processor limit exposes only one CPU, the runner explains why the packed/spread comparison requires two. An optional `--cpus A B` fixes a known pair inside the allowed mask. Use the same pair across comparison runs.
- The elapsed time varies with clock speed, power and background work. The printed block counter advances eight times in a full run. The gain at 64 MiB can remain high if two workers do not saturate memory throughput. Preserve that observation.
- `src/scan.c` contains the read kernel. `src/bench.c` handles placement, measurement and validation. `scripts/design.py` defines the experimental cells. `environment.py` and `host.ps1` record the platform. `run.py`, `analyze.py` and `figures.py` execute, validate, summarize and plot the experiment. Only the plotting step requires Matplotlib.

## Technical references

- AMD, [Ryzen 5 PRO 7530U specifications](https://www.amd.com/en/support/downloads/drivers.html/processors/ryzen-pro/ryzen-pro-7000-series/amd-ryzen-5-pro-7530u.html).
- Microsoft Learn, [Comparing WSL versions](https://learn.microsoft.com/en-us/windows/wsl/compare-versions) and [basic WSL commands](https://learn.microsoft.com/en-us/windows/wsl/basic-commands).
- Linux man-pages, [sched_setaffinity](https://man7.org/linux/man-pages/man2/sched_setaffinity.2.html), [getrusage](https://man7.org/linux/man-pages/man2/getrusage.2.html) and [perf_event_open](https://man7.org/linux/man-pages/man2/perf_event_open.2.html).
