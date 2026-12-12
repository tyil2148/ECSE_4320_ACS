# A4 — Concurrent Data Structures and Memory Coherence

This project compares a single global mutex with 256 striped mutexes on the same C++17 hash table. The full run performs verification, randomized timing trials, the independent false-sharing experiment, CSV analysis and plotting. An optional command fills an editable copy of the Word report from your own run.

## 1. Prepare Ubuntu in WSL

Extract the ZIP into your Linux home folder. The folder inside the archive is named **a4**. If it is already there, skip the unzip step. Use Ubuntu 22.04 or newer with Python 3.10+ and GCC. In the WSL terminal run the following, replacing YOUR_NAME with your Windows account folder if extracting from Downloads.

```bash
sudo apt update
sudo apt install -y build-essential linux-libc-dev python3 python3-venv unzip zip valgrind
cd ~
unzip "/mnt/c/Users/YOUR_NAME/Downloads/A4_Concurrent_Hash_Table.zip"
cd ~/a4
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
nproc
lscpu
```

Valgrind supplies the optional Helgrind fallback. The program uses the Linux perf_event_open interface directly and does not need a matching perf executable. Run the project as your normal WSL user. The benchmark uses memory and ordinary result files only.

## 2. Verify the setup

```bash
cd ~/a4
.venv/bin/python tests/check_analysis.py
.venv/bin/python scripts/run.py --profile smoke --out results/smoke_01
cat results/smoke_01/tests/summary.json
```

The smoke profile uses 10,000 keys, up to two workers, 50,000 table operations, 250,000 counter increments and two trials. It checks execution and plotting. Use the full profile for the report.

## 3. Collect the measurements

Connect AC power, keep the Windows power mode fixed, close heavy background tasks, avoid downloads and keep the laptop awake. Allow temperature to settle after a heavy task. Check the CPU count exposed to WSL. With 12 logical CPUs available the full plan uses 1, 2, 4, 6, 8 and 12 workers. If the guest exposes fewer CPUs the runner adjusts the grid. At least two are needed to measure concurrency. Guest pinning does not control host scheduling.

Run the following command once. It includes all five repetitions. Optionally append `--notes "your actual power mode, background load and other conditions"`.

```bash
.venv/bin/python scripts/run.py --profile full --out results/full_01
```

At six thread counts the full plan contains 840 individual timed trials. This is 12 workload/size combinations plus one hot-key case and one counter comparison, each with two variants, six thread counts and five repetitions. A progress line follows each trial. Keep WSL open. The code refuses to overwrite a prior run. For a fresh repeat change the output name.

If interrupted between trials, restore the same conditions and use the same profile, trial count, software and CPU configuration. The runner verifies the saved plan, identifiers and code hashes, then skips complete rows. Record interruptions in your analysis. A fresh run is preferable after a material change.

```bash
.venv/bin/python scripts/run.py --profile full --out results/full_01 --resume
```

If only the plot stage failed, restore the dependencies and rerun analysis without collecting new data.

```bash
.venv/bin/python scripts/analyze.py results/full_01
```

## 4. Generate the report copy

```bash
.venv/bin/python scripts/fill_report.py results/full_01
explorer.exe "$(wslpath -w "$PWD/results/full_01")"
```

The generator reads the original **report/A4_Report.docx** from the project. Keep its table order and figure markers intact. It creates **results/full_01/A4_Measured.docx** with measured tables, plots, run date, worker counts and test status. To regenerate without overwriting edits, append `--output results/full_01/A4_Measured_v2.docx`. Edit the generated copy. You may also fill the supplied blank template manually.

Replace all bracketed text, including the run conditions and AI disclosure. Check your name and course, ensure the host and trial count match, and discuss these observations in plain language.

- Compare both designs at one worker and at the highest worker count. Use the quartiles to judge run variability. A ratio below one means the striped version lost throughput. Its larger lock footprint can cost more when there is little contention.
- Read the three mixed-workload panels in sizes.png. Compare throughput at the same worker count. The load factors differ slightly because the bucket counts round upward. Insertions include allocation, and additional batches at smaller sizes may also change locality.
- Use each design’s speedup, p95, p99 and effective serial fraction. Identify a plateau or slowdown if the measurements support it. Waiting, scheduler activity, allocation, shared hardware threads and thermal limits can all matter.
- At one million keys compare hot with mixed for each design. Hot keys restrict the number of useful stripes but may improve locality. Compare padded with packed counters at one worker and the maximum. A gap that grows with more workers is consistent with false sharing. The counter experiment is separate from the table and cannot quantify the table’s coherence traffic.
- Check event_status.csv and coverage in summary.csv before discussing hardware events. A missing count is not a zero. Give the recorded reason if WSL cannot expose events. Finish with the most important measured tradeoff and the applicable workload.

To preserve the evidence after editing the document, run this from the project root.

```bash
cd results
zip -r full_01.zip full_01
cd ..
```

The .gitignore file excludes local results by default. Attach the results ZIP separately if submitting the source through Git.

## Experiment details

| Variable | Full setting |
|---|---|
| Table | Separate chaining with one vector per bucket, 32-bit keys, 64-bit values |
| Synchronization | One global mutex or 256 aligned stripe mutexes. Identical bucket layout |
| Key counts | 10,000 / 100,000 / 1,000,000 |
| Main workloads | 100% lookup, 100% unique insert, 80% update + 20% lookup, 70% lookup + 30% update |
| Hot-key control | 70/30 at one million keys. Exactly 90% of each operation type is routed to keys 0–15. The remainder draws from the whole range |
| Table operations | 1,000,000 total per timed trial, fixed across thread counts. Insert batches use fresh empty tables |
| False sharing | 10,000,000 total relaxed atomic increments per trial. 8-byte packed versus 64-byte aligned and padded slots. Each worker owns one slot |
| Thread grid | 1, 2, 4, 6, 8, 12, 16 up to the affinity limit, plus the visible limit if lower than 16 |
| Repetitions | Five. Seed 4320 plus repetition number, starting at 1. Paired design order and case order randomized |
| Latency | One random operation from each block of 128 including the last partial block, 7,813 samples per full table trial |
| Timing | Monotonic steady clock, precomputed inputs, synchronized workers, guest CPU affinity, short warm-up |

Each worker handles a fixed contiguous portion of the input. All designs use the same trace for a given workload, size and repetition across all thread counts. The worker loop includes trace loads, operation calls, result checks and occasional timing. Insert batches start empty so the experiment never silently turns into duplicate updates. Other table cases use successful operations on existing keys only. Erase is implemented and stress tested. The update-heavy workload is the assignment’s alternative to erase-heavy timing.

Warm-up uses up to max(1,000, floor(50,000/p)) requests per worker, using lookups on populated tables and a disposable table for insertions. Counters warm up with up to 50,000 increments per worker and then reset. Each worker starts timing after a barrier, and elapsed time is the interval from the earliest start to the latest finish. Batch times are summed. Setup, allocation of the outer bucket array, prefill, trace construction, thread creation, snapshots and plotting are outside the interval. Per-chain growth is inside. Every timed table call must succeed. Final keys are checked after joining. Every counter is checked against that worker’s assigned increment count.

## Evidence and metric definitions

| File under the run directory | Contents |
|---|---|
| metadata.json and plan.json | Guest kernel, CPU order and topology, build and package details, notes, source hashes, exact trial sequence and seeds |
| tests/summary.json and tests/*.log | Correctness checks, detector result, errors or fallback evidence |
| raw.csv | One row per trial with CPU IDs, requested and completed counts, elapsed ns, sample count, latency, checksum, event totals, availability and coverage |
| processed/summary.csv | All configurations, median throughput and latency, quartiles, normalized events, ratios and scaling metrics |
| processed/report_rows.csv | Highest worker count at the largest size, including hot keys and counter layouts |
| processed/event_status.csv | Status frequencies by hardware event across trials |
| plots/ | Four workload panels for throughput, speedup, p95 and p99 at each size, plus sizes.png, tails.png and sharing.png |

Throughput in millions of operations per second is 1,000 × operations / elapsed ns. Rates use medians, with linearly interpolated first and third quartiles. Latency percentiles are nearest-rank values over the pooled worker samples of each trial, then medians across trials. The counter loop has no per-increment timing to avoid obscuring false sharing. The checksum keeps read results observable. Concurrent updates can legitimately change the checksum.

Speedup is the ratio of medians relative to the same design at one worker. Efficiency is speedup divided by p. Effective serial fraction is (1/S − 1/p)/(1 − 1/p) for p > 1. It is intentionally left unclamped. The column vs_baseline divides by the global or packed median for the same case. hot_vs_uniform divides hot throughput by uniform mixed throughput. These ratios are dimensionless.

Each worker opens four user-mode events for its own timed loops. Counters include minor timing and event-control overhead. Counts are scaled for multiplexing. Coverage is the minimum running/enabled time ratio over workers, then the minimum over valid trials. Interpret low coverage cautiously. Any worker missing an event invalidates that trial's total for the event. A configuration median requires all trials to have that event. Generic cache events are hardware dependent. LLC load misses and cache misses are distinct requests. They do not directly count line invalidations.

Statuses such as open_errno_1 or open_errno_13 indicate permission errors. Other errors may reflect unsupported events or virtualization. Decode a reported number with `python3 -c "import os; print(os.strerror(2))"`, replacing 2 with the actual errno. Check the metadata and report the specific observation. Do not change security settings to collect counters.

## Verification and source map

- **src/table.hpp** implements the API and lock ownership. Only the bucket’s mutex is held at any time. Successful requests take effect at their read or mutation under the lock. Failed ones take effect at their protected presence check. Readers copy values. A snapshot requires all workers to have stopped.
- **tests/stress.cpp** checks edge cases and same-key winners. The shared-key test logs under the lock and replays against std::map. The independent test has shared buckets but worker-owned keys and no logging. Both compare replies and exact final contents. Full verification runs eight rounds of each family per design with 20,000 operations per worker and up to 12 workers. Run `make check` for a shorter manual check.
- **scripts/run.py** compiles the release benchmark and a separate stress executable. It tries ThreadSanitizer with two rounds of 5,000 operations per worker and up to four workers. On recognized startup or build failures it tries Helgrind with two rounds of 1,000. If both are unavailable, it records why and adds three 12-round stress runs of 30,000 operations per worker with seeds 5200–5202. Inspect warnings, crashes and timeouts before trusting a run. A race report does not trigger a silent fallback.
- **src/bench.cpp** handles workloads, affinity, timing, worker-local samples and the isolated counter layouts. **src/events.hpp** manages the Linux events. **scripts/analyze.py** validates the completed trial plan and writes tables and plots. **tests/check_analysis.py** checks pair completeness and arithmetic using temporary synthetic inputs. **scripts/fill_report.py** populates the report copy.
- The race detector covers table operations in the stress suite. It cannot prove the absence of races, starvation or deadlocks. A 300-second ordinary stress timeout and a 240-second individual benchmark timeout prevent indefinite hangs.

## Rubric checklist

| Category | Points | Evidence |
|---|---:|---|
| Correctness and implementation | 25 | Common API, invariants, memory safety, reference checks, report pp. 1–2 |
| Synchronization comparison | 25 | Same table, paired sequences, coarse and striped designs, pp. 1 and 4–6 |
| Stress, race and false sharing | 20 | Test logs and fallback policy, packed and padded counters, pp. 2 and 6 |
| Experimental rigor | 20 | Repetition plan, seeds, CPU placement, timing, raw data and PMU status, pp. 2–3 |
| Analysis and insight | 25 | Throughput, scaling, tail latency, Amdahl estimate, hot keys and coherence, pp. 4–6 |
| Report and AI use | 15 | Editable report, figures, AI-use note, concurrency bug and source map |

The measured conclusions, final check of working conditions and personal verification statement remain for the author. Keep the disclosure accurate if further assistance is used.
