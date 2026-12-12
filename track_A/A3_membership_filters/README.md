# ECSE 4320 • A3 Approximate Membership Filters

C++17 implements blocked Bloom, XOR and Cuckoo filters. Python schedules reproducible experiments, checks the raw records and generates the figures and a measured Word draft. The supplied A3_Report.docx is the blank report used by the analysis script. Leave that file in place.

## Start in Ubuntu on WSL

Use an Ubuntu WSL terminal with Python 3.10+ and GCC 11+ (for example, Ubuntu 22.04 or 24.04). Put the ZIP in your Linux home directory. If it is in Windows Downloads, use the Explorer address bar to open `\\wsl.localhost\Ubuntu\home\YOUR_LINUX_USER` with your distribution and username, or copy it from `/mnt/c/Users/YOUR_WINDOWS_USER/Downloads/`.

```bash
cd ~
sudo apt update
sudo apt install -y build-essential python3 python3-venv unzip zip
unzip A3_Approximate_Membership_Filters.zip
cd A3
bash scripts/setup.sh
.venv/bin/python scripts/run.py --profile smoke --out results/smoke_01
```

The setup script installs Matplotlib and python-docx in a local environment and compiles and tests the filters. No separate Python activation is needed. The smoke run should finish with 168 jobs, 474 verified measurement rows, four PNGs and CSV files. Ignore smoke timings. The report is populated only with the unmodified full experiment settings.

## Run the experiment once

Plug in the laptop, keep the same power mode throughout, close heavy background programs and prevent sleep. Use the WSL Linux filesystem. Check `nproc`, `free -h` and `lscpu`. The largest XOR build uses roughly 420 MB for construction arrays and keys, plus process overhead. Leave at least 1 GiB of available guest memory as a practical margin. No GPU, administrator access or performance counters are needed during the experiment.

```bash
.venv/bin/python scripts/run.py --profile full --out results/full_01
```

Append `--notes "your actual power mode and background activity"` to record conditions. Record `wsl.exe -l -v` in PowerShell if needed to identify the WSL version. The guest may expose fewer virtual processors or different cache details than the host. Keep that distinction in the report.

The command runs **420 jobs** sequentially. Each of 5 trials has 42 full builds and 42 update cases. It verifies 1,185 measurement rows in total. The counter advances once per job. A 10M XOR build can take substantially longer than a small update test. Use `--plan` to print the counts without compiling or running. To repeat the whole study independently, use a new directory such as `results/full_02` and document the seeds.

### Recovery

If interrupted, resume with the same settings and source code. Only completed job directories are reused. Run a single driver at a time.

```bash
.venv/bin/python scripts/run.py --profile full --out results/full_01 --resume
```

To regenerate tables, figures and the measured draft from completed raw data without rerunning the benchmark, use the following command. Existing Word drafts are preserved with numbered copies. Derived CSVs, plots and the values guide are regenerated.

```bash
.venv/bin/python scripts/analyze.py results/full_01
```

If the guest is memory constrained, use a new output directory after reducing `sizes` in config/full.json. Keep three distinct sizes when possible. The figures and CSVs still work, but update the report manually for any changed protocol. If fewer than eight guest CPUs are available, document oversubscription or reduce max_threads to a power of two. For an independent rerun with different input keys, change only the base seed and retain both manifests.

## Finish the report

1. Open `results/full_01/A3_Measured_Draft.docx`. The full run inserts all four figures and Table 1. Fill in the date and actual host details. Work in a separate copy if desired.
2. Use `report_values.md` in the run directory to replace the remaining bracketed prompts. It collects three target comparisons, size and mix effects, parallel speedups and 10-bit update statistics. Use the CSVs for more digits or other widths.
3. Check actual FPR, failed inserts, timing variability and any setup failures before drawing conclusions. Credit the AI assistance accurately and check the course policy.
4. Preserve the raw directory, manifest, host records and scripts. For a portable copy of the entire result folder run `zip -r full_01.zip results/full_01` from A3. The supplied .gitignore excludes local runs. Include the data archive separately if submitting via Git.
5. From WSL, `explorer.exe results/full_01` opens that folder in Windows Explorer when interop is enabled. You can also use `cd results/full_01 && explorer.exe .` in a new terminal from A3.

## What is measured

| Dimension | Full setting |
| --- | --- |
| Data and trials | 1M, 5M and 10M unique 64-bit keys, five paired seeds. Jobs randomized within each trial. |
| Target FPR | 5%, 1%, 0.1% design ceilings. Check measured FPR for each trial. |
| Blocked Bloom | 512-bit aligned blocks, (7,4), (11,7), (17,10) design bits/key and probes. |
| XOR | 5, 7, 10 target widths plus 8, 12, 16 bits. Three disjoint regions, about 1.25 slots/key and up to 32 peel attempts. |
| Cuckoo | 8, 10, 13 target widths plus 12 and 16 bits. Four slots/bucket, 90% nominal lookup occupancy, 500-kick bound. |
| Validation | All members and 5M independent absent probes per build. Every update survivor and successful new key is checked. |
| Lookups | 0%, 50%, 90% absent. One warm-up then complete 1M-query passes for at least 60 ms. A second one-thread pass samples 50,000 single calls. |
| Scaling | 1, 2, 4, 8 OpenMP readers at 90% absent, 1% target, each size. Updates stay single-threaded. |
| Updates | 1M design capacity, 50%, 70%, 80%, 90%, 95%, 97%, 98% requested starting load. 10,000 attempts per operation. All five Cuckoo widths and the middle Bloom configuration. |

### Fair comparisons and implementation details

- The generator uses a reversible SplitMix64 finalizer on distinct ID ranges for members, accuracy negatives, timed negatives and new inserts. Trials vary both data and filter salts. Uniform random positives sample with replacement. Within a trial, a given set size and mix use identical queries for all filters. The negative ratio refers to true absence, independent of filter answers.
- Target settings are fixed before measurements. For an f-bit XOR fingerprint, the idealized collision probability is 2^(-f). Cuckoo checks up to eight slots, so a conservative bound with uniform nonzero fingerprints is 8/(2^f - 1). Bloom uses extra space above the unblocked ideal to allow uneven block populations. Compare measured accuracy with the design target, including any misses. Equal widths need not mean equal FPR.
- Space includes sizeof(filter) plus backing vector capacity. It excludes the allocator, input, query array and temporary construction workspace. Explicit packing preserves fractional bytes per slot. Build time includes allocation, filling and any rebuilds. The main Cuckoo test retries a failed complete build with a new salt up to 16 attempts and aborts if no attempt succeeds. The update sweep keeps failures visible.
- Cuckoo alternates use an odd reflection offset modulo an even bucket count. Applying the same mapping twice returns the original bucket. Zero denotes an empty slot. Duplicate fingerprints are stored as separate entries. Deletion requires a known member and matching multiplicity. Failed displacement paths roll back in reverse order, including repeated visits to a slot.
- Cuckoo updates start from the realized occupancy after a fixed number of attempted prefills. Deletion uses a separate copy, and prefill, shuffling, copying and survivor checks are outside the timed batches. The load can change by at most one percentage point during each batch. Bloom load means fraction of planned key count, not fraction of set bits. Neither plain Bloom nor static XOR supports deletion. XOR has build timing only for writes.
- Throughput includes scan coordination, answer counting and, for Cuckoo inserts, recording per-key success. Single-query timings use steady_clock and include timer overhead. Read-only workers share one filter and use static query ranges. No pinning is imposed. OpenMP dynamic teams are disabled and waiting is passive. Thread counts and lookup mixes run in fixed order within a build. Warm-cache reuse, operating system scheduling and clock changes can affect results.
- The charts emphasize the 1% settings and largest data set. CSVs include all sizes, widths and mixes. Interpret cache effects using the footprint, layout and working-set sweep. There are no hardware counter measurements. Zero observed false positives do not establish zero error probability.

## Code and data map

| File | Purpose |
| --- | --- |
| src/filters.hpp | Packed fields, aligned Bloom, static XOR peeling and dynamic Cuckoo API |
| src/bench.cpp | Isolated C++ measurements, key generation, checks and histograms |
| tests/check.cpp | Bit boundaries, duplicate XOR input, false-positive deletion, rollback and other invariants |
| scripts/run.py | Build, tests, deterministic job order, metadata and resume |
| scripts/analyze.py and scripts/guide.py | Audit, trial summaries, plots, measured Word copy and report values |
| config/*.json | Full and reduced settings |
| manifest.json, host_*.json | Plan, seeds, source hashes, compiler, CPU, Linux environment, operator notes |
| raw/NNNN/rows.json | Original counts, timings and settings per job. The job number is one-based in the manifest. |
| raw/NNNN/latency.csv | Exact timing histogram per mix in nanoseconds for each lookup job |
| processed/trials.csv | Flattened raw measurements plus paired speedup and target flags |
| processed/build.csv | Bytes, bits per entry, FPR, build time, retries where applicable |
| processed/lookup.csv | Mops/s, speedup, p50, p95 and p99 by mix and thread count |
| processed/update.csv | Actual loads, accepted/attempted throughput, deletion, failures and eviction counts |
| processed/analysis_versions.json | Matplotlib, NumPy and python-docx versions |
| plots/ | space_size.png, lookup.png, scaling.png and updates.png |

The primary field in each aggregate CSV is the median. Suffixes _min and _max give the range. Selected counts also have _sum. Percent fields are in percent units. Blank fields mean the operation or measurement does not apply. The param field means Bloom design bits/key or fingerprint width. The actual FPR is 100 × fp / negatives. Speedup is paired within a trial before taking the median. Kicks count attempted displacements even if rolled back. Insert throughput divides successful inserts by all elapsed batch time. Attempt rate counts failures as attempts. Prefill failures are separate.

## Rubric checklist

| Category | Evidence |
| --- | --- |
| Implementation, 60 | Three C++ filters, supported operation APIs, correctness tests and per-job validation |
| Experiment design, 35 | Paired workloads, independent negatives, target and width settings, size and load sweeps |
| Performance results, 40 | Five-trial statistics, four multi-panel figures, lookup tails, updates and read scaling generated by the full run |
| Analysis and insight, 30 | Report pages 3–5 connect space, error rate, cache locality, evictions and update requirements. Complete the bracketed analysis using the measured data. |
| Reproducibility and AI use, 15 | Run scripts, machine details, raw records, controlled deletion pitfall, AI_USE.md and report disclosure |

Run `make test` for the standalone correctness suite. Optional `make sanitize` runs AddressSanitizer and UndefinedBehaviorSanitizer on that suite. If a restricted tracing environment blocks LeakSanitizer, `ASAN_OPTIONS=detect_leaks=0 make sanitize` leaves the address and undefined-behavior checks enabled.
