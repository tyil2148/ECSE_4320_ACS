# Cache and Memory Performance Profiling

Project 2 for Advanced Computer Systems. This package implements the supplied assignment and its 185-point rubric for an AMD Ryzen 5 PRO 7530U laptop using x64 Windows 11 and WSL2. It contains **no laptop measurements or invented results**. The report methods are written; clearly marked result fields await your runs.

## 1. Quick start in Ubuntu on WSL2

Keep the extracted project inside the Linux filesystem, for example `~/cache_memory_project`, so builds and data writes do not depend on `/mnt/c` filesystem performance. These are memory benchmarks, so the working directory is not the timed data source.

```bash
sudo apt update
sudo apt install build-essential python3 python3-venv
cd ~/cache_memory_project
bash scripts/setup_wsl.sh

# Validate the complete workflow with deliberately small buffers.
.venv/bin/python scripts/run.py --profile smoke --trials 2 --ms 30 --out results/smoke_01
.venv/bin/python scripts/analyze.py results/smoke_01

# Preview the exact full experiment matrix before running it.
.venv/bin/python scripts/run.py --profile full --plan-only --out results/plan_01

# Collect your actual report data. Use a fresh directory for every run.
.venv/bin/python scripts/run.py --profile full --trials 5 --ms 250 --out results/full_01
.venv/bin/python scripts/analyze.py results/full_01
```

The full suite can take tens of minutes, depending on page initialization, memory size, and supported CPU features. Each repetition launches a separate process; all allocations, permutations, first touches, and warmups occur outside the timed region. The smoke profile validates operation and plots. **Its small footprints do not establish L1/L2/LLC/DRAM baselines and must not be used as final results.**

If `matplotlib` is missing, use `.venv/bin/python -m pip install -r requirements.txt` and rerun only `analyze.py`. Raw data remains intact. The collector and summary calculation need only Python's standard library; `--no-plots` works without plotting dependencies.

In Windows PowerShell, capture the host configuration separately:

```powershell
powershell -ExecutionPolicy Bypass -File .\scripts\host_configuration.ps1 > host_configuration.txt
```

Copy that text into the actual run directory. The script only reads settings. Record laptop RAM configuration (capacity, channel population, and rated memory speed if known), AC power, Windows power mode, other active software, room/thermal conditions, and any WSL VM limits in `report/ENVIRONMENT_NOTES.md`.

## 2. What to run and what to submit

- `src/membench.cpp`: C++17 benchmark, Linux memory management, thread affinity, and direct `perf_event_open` counter collection. No Intel-only MLC dependency.
- `scripts/run.py`: full matrix, randomized trial order, memory budget checks, raw results, exact commands, system metadata and source hashes.
- `scripts/analyze.py`: per-configuration statistics, baseline table, knee candidates, audit, and plots with sample-SD error bars.
- `scripts/host_configuration.ps1`: Windows, WSL and power-policy snapshot.
- `tests/test_suite.py`: ring coverage, numerical kernels, mix/accounting, loaded-worker, missing-counter and pipeline checks.
- `scripts/build_report.py`: optional report rebuild from Markdown; install requirements-report.txt to use it.
- `report/Cache_Memory_Report.docx`: editable report; `report/Cache_Memory_Report.md`: plain-text report source.
- `report/RUBRIC_MAP.md`: every requirement mapped to code, output and report sections.
- `report/RESULTS_GUIDE.md`: exact completion steps and evidence to insert.

Submit the report after filling its placeholders, your run's raw and processed files, source code, and scripts. Preserve `plan.json`, `commands.jsonl`, `system_before.json`, `system_after.json`, and `host_configuration.txt` with the data. `membench_used` retains the actual executable. The package does not include container test data as experimental evidence.

## 3. Measurement definitions and controls

**Latency:** one dependency chain loads the next address from the current node. A single randomized cycle visits every node exactly once per traversal, with no accidental short cycles. One pointer occupies one 64-byte cache line by default. The pointer itself is 8 bytes. The chase is warmed once and timed in batches of 4096 dependent loads using `CLOCK_MONOTONIC_RAW`. Minimum back-to-back clock overhead is recorded but not subtracted. The loop and occasional clock checks contribute to observed latency, especially in L1. No `clflush` is used: these are warm steady-state capacity tests. “Zero queue” means one benchmark demand load in flight, without intentional background load; OS, Windows and prefetch activity still exist.

**Baseline candidates:** half of guest-reported L1D, half of L2, half of LLC, and at least four times LLC for DRAM. Default planning fallbacks are 32 KiB L1D, 512 KiB L2 per core and 16 MiB LLC. The expected 3 MiB aggregate L2 on this six-core model is not a per-core cache. Validate actual transition regions on the working-set plot before assigning per-level baseline names. The collector records sysfs data; planning fallbacks are never reported as detected facts.

**Useful bandwidth:** explicitly requested load/store payload bytes divided by wall time. GB/s means decimal 10^9 bytes/s; KiB/MiB are binary. Access granularities are 8 or 64 bytes; strides are 64, 256, or 1024 bytes. Each access is an explicit volatile scalar load/store, so the compiler cannot remove it. Vectorization is deliberately disabled for controlled comparisons. This is not a claim of peak STREAM bandwidth. Sequential and random stream modes both load a precomputed address-order array, whose overhead is recorded and excluded from the useful byte count.

**Read/write mixes:** 100/0, 0/100, 70/30, 50/50 by logical accesses. A deterministic ten-access schedule selects reads and writes; short remainder groups can change the exact fraction, which is saved as `actual_read_fraction`. Writes are temporal stores of computed values, not read-modify-write operations. `mfence` completes stores at each batch end, but does not force dirty cache lines to DRAM. Write allocation, eviction, line amplification and index reads mean useful bandwidth is not DRAM bus traffic. Never label reciprocal stream throughput as memory-load latency.

**Equal line footprint across strides:** the full pattern/mix sweep fixes visited line footprint at `max(64 MiB, 4 × LLC)` and expands virtual span by `stride/64`. For a 16 MiB LLC, spans are 64, 256 and 1024 MiB. This prevents 1024-byte strides from silently reducing the visited cache footprint to an LLC-resident size. The index array is additional traffic. `--dram-mib` overrides the line footprint, not the largest virtual span.

**Loaded latency:** a pinned randomized DRAM-candidate chase runs while 0 through the available background vCPUs stream private disjoint arrays. Guest topology is used to place one worker per core before SMT siblings; the probe has a reserved vCPU. The full matrix covers all four mixes. This is the required read/write latency comparison: the probe always reads, including under write-only background traffic. It is not a direct write service-time measurement. Worker pages are first-touched on their assigned vCPU. The synchronized release starts a shared observation period; workers finish their current full-array batch after stop. Aggregate load bandwidth is the sum of worker payload/worker active time. `load_tail_ns` records the maximum duration overrun relative to the probe. Increase `--ms` to 1000 or more if `load_tail_fraction` is material (for example >0.05), and rerun that sweep. Timing tails and startup make these finite-window estimates.

**Pinning and isolation:** Linux affinity pins each thread to a guest vCPU. WSL2's host scheduler still controls the physical core. The suite does not reserve Windows cores, disable SMT, change governors, disable prefetchers, or guarantee host isolation. Close other work, use AC power and a stable Windows power mode; record settings. Linux governor files may be unavailable in WSL. Do not interpret unavailable files as a fixed clock. The advertised 2.00 GHz is not measured operating frequency.

**Repetitions:** the default is five independently launched trials with a reproducible shuffle across configurations. Seed changes by repetition but is shared across matched configurations within that repetition. Summaries report mean, median, sample standard deviation, minimum and maximum, plus n. Plots use ±1 sample SD, not a confidence interval. Keep outliers; diagnose them from logs. A single trial's displayed zero SD means no variance estimate, not perfect repeatability.

**Memory budget:** configurations estimated above 65% of currently available guest/cgroup memory are recorded as skipped instead of silently shrinking the footprint. Full-page initialization may take longer than measurement. Reduce concurrent workers or increase WSL memory only if the host has sufficient headroom; document the change. Avoid paging and swap during measurements. A skipped required experiment needs a rerun or a stated limitation.

## 4. Cache and TLB correlation

Two elementwise kernels are included: `z[i] = x[i] * y[i]` and `y[i] = 0.5*x[i] + y[i]`. Each visits sequential or shuffled indices over combined array footprints from L1 to DRAM. Both count 24 useful bytes per element (two reads and one store); AXPY has a read-modify-write at the algorithm level. An index-array load is additional traffic for both. `ns_per_operation` means ns/element here. Volatile double arrays enforce the accesses; this controlled scalar implementation should not be compared as an optimized vectorized BLAS kernel.

The TLB sweep matches the number of visited cache lines between compact storage and one line per 4 KiB page. In spread mode the line offset rotates through the 64 line positions within each page to reduce same-set cache conflicts. A random dependent cycle visits the same logical node order across page policies. Compact and spread tests have equal visited cache-line footprint, but different virtual spans and physical allocation, so cache effects are reduced rather than eliminated. Use counters to support any TLB explanation.

Base mode applies `MADV_NOHUGEPAGE`; THP mode requests `MADV_HUGEPAGE`; explicit mode requests 2 MiB `MAP_HUGETLB` pages. `/proc/self/smaps` is read for the actual mapping and records `AnonHugePages`, kernel/MMU page size and mapped bytes. `thp_not_observed` is a failed huge-page comparison, not evidence that huge pages do not help. `thp_partial` must be described as partial backing. Huge pages are never assumed merely because advice succeeded. A request for explicit pages can fail if no pool is configured; this is saved as unsupported. No privileged settings are changed. Do not invent a huge-page result or replace it with zero.

The suite directly requests per-thread user-space cycles, instructions, generic cache references/misses, L1D read misses and DTLB read misses. It times only the kernel plus small timing-loop overhead; allocation/warmup are outside counter collection. Event FDs run independently, so multiplexing can differ; raw count, enabled/running time and scaled count are retained. Analysis excludes normalized counters below 90% running time. Ratios are indicative even above this threshold because events are not guaranteed simultaneous. Re-run selected cases with fewer events if stronger ratio precision is needed.

Generic `cache_misses` is not automatically an L1 miss or an exact DRAM transaction. Linux event mapping is architecture/kernel-specific. `dtlb_read_misses` is the supported generic read-miss event, not necessarily completed page walks. Validate event definitions with `perf list` and AMD documentation before making level-specific claims. Raw setup errors stay in each row. The metadata captures `perf list` if installed, but the counter implementation does not require the perf executable. Missing counters cannot satisfy the rubric's measured counter-correlation requirement. If WSL exposes no usable PMU, run the same source on an accessible native Linux system with PMU access, keep its data separate, and identify the different platform in the report; otherwise report the rubric limitation plainly.

## 5. Interpreting intensity and the knee

`knee_candidates.csv` marks the first tested positive thread count reaching 90% of the observed peak useful load bandwidth. This is an operational candidate, not an automatic proof of saturation. If it occurs at the last point, no plateau has been demonstrated. Inspect the throughput/latency curve, error bars, neighboring thread counts, per-step marginal bandwidth and latency costs, and overlap with SMT usage. Add denser counts by editing `counts` in `scripts/run.py` if needed. A lower maximum does not imply the DRAM bus is saturated; the scalar generator, core execution, cache hierarchy and host scheduling can limit it.

Little's Law states `N = lambda × W` for the **same request population** in steady state. For measured bus bandwidth B and 64-byte transactions, `lambda = B/64`. Our B is useful mixed stream traffic while W is a separate dependent read probe. Consequently `B_GBps × W_ns / 64` is saved only as a labeled illustrative proxy; it is **not measured queue depth, outstanding requests, or an exact memory-level parallelism estimate**. Write/RFO traffic and 8-byte accesses further break a direct bus interpretation. Explain that extra concurrency can raise throughput until a bottleneck makes queueing delay rise, and include the proxy with these qualifications. A serialized probe has one benchmark demand request at a time; background thread count is not outstanding memory-request count.

AMAT in hierarchical form is `tL1 + mL1 * (tL2 + mL2 * (tLLC + mLLC * tDRAM))`, using **conditional** miss rates and incremental penalties. Measured end-to-end hit-latency plateaus include traversal overhead and are not automatically additive penalties. Generic counters do not supply every conditional level miss rate; do not substitute generic aggregate misses into all terms or equate every extra ns with DRAM. Use the formula qualitatively unless valid level-specific measurements are available. Both AMAT and Little's Law are discussed in the report.

## 6. Outputs and figures

Every attempted trial is in `raw.jsonl` and `raw.csv`, including skipped/error/unsupported rows. `commands.jsonl` preserves actual executed commands and stdout/stderr; skip reasons remain in raw data. Analysis excludes failed trials without deleting them.

`processed/summary.csv`, `baseline_table.csv`, `knee_candidates.csv`, and `audit.json` are produced from actual runs. Figures are PNG and PDF:

1. `01_working_set`: dependent latency with reported cache capacities annotated.
2. `02_pattern_mix`: bandwidth vs stride, all patterns, granularities and mixes.
3. `03_pattern_latency`: dependent-read pattern/stride latency.
4. `04_loaded_latency`: throughput vs probe latency and throughput vs threads, all mixes.
5. `05_page_locality`: compact/spread comparison with observed page backing in labels.
6. `06_kernel_runtime`: multiply and AXPY runtime by footprint/pattern.
7. `07_cache_miss_correlation`: generic cache misses vs kernel time, if counters exist.
8. `08_tlb_miss_correlation`: DTLB misses vs kernel time, if counters exist.
9. `09_tlb_counter_impact`: DTLB misses vs page locality, if counters exist.
10. `10_pitfall`: identical stream loop over a cache-resident and DRAM-candidate footprint.

Unavailable counter plots are omitted, not replaced by artificial plots. Audit the counter status and page status fields. Cache annotations mark nominal capacity boundaries; effective transitions may differ due to associativity, sharing, indexing and prefetch.

## 7. Reruns and individual commands

```bash
# Longer loaded runs reduce worker tail effects.
.venv/bin/python scripts/run.py --profile full --experiments loaded --trials 7 --ms 1000 --out results/loaded_long_01

# Select an explicit topology after inspecting lscpu -e and metadata.
# The first CPU is the probe; all listed CPUs must be allowed by affinity.
.venv/bin/python scripts/run.py --profile full --cpus 0,2,4,6,8,10,1,3,5,7,9,11 --out results/pinned_01

# Example individual random latency run; change CPU to an allowed vCPU.
./build/membench --mode chase --cpu 0 --bytes 67108864 --stride 64 --pattern random --pages base --ms 500 --seed 7530
```

The CPU list above is only an example, not an assertion about your laptop's numbering. Default detection is preferable if the topology is exposed correctly. The suite is Linux-oriented and does not build natively with MSVC; WSL2 and native Linux use the same source. Do not use WSL1 data interchangeably with WSL2 data.

## 8. AI use and source references

AI assistance was used to draft benchmark code, scripts, methodology and report text. The student must run the suite, inspect the source, validate the measurements and event semantics, complete the interpretation, and follow course disclosure rules. The report includes an editable disclosure. No actual results were generated for the report.

Technical references (accessed 21 October 2026):

- Linux man-pages, `perf_event_open(2)`: https://man7.org/linux/man-pages/man2/perf_event_open.2.html
- Linux kernel documentation, Transparent Hugepage Support: https://docs.kernel.org/admin-guide/mm/transhuge.html
- Microsoft Learn, Advanced settings configuration in WSL: https://learn.microsoft.com/en-us/windows/wsl/wsl-config
- Project 2 assignment and 185-point grading rubric supplied by the student.
