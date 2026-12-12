# Project A2 — Dense vs. sparse matrix multiplication

Measure when computing C = A × B with an already compressed A is faster than dense GEMM, and how often A must be reused to recover the cost of conversion. Both CPU kernels are implemented here in C++17. The project targets an x86-64 Ubuntu WSL guest on a Ryzen 5 PRO 7530U. The optional GPU extension is outside this CPU study.

## Run on the laptop

In Ubuntu/WSL, use a directory in your Linux home. If the ZIP is in Windows Downloads, substitute your Windows account in the first path below.

~~~bash
sudo apt update
sudo apt install -y build-essential binutils python3 python3-venv unzip
cd ~
unzip "/mnt/c/Users/YOUR_WINDOWS_ACCOUNT/Downloads/A2_Dense_Sparse.zip"
cd A2_Dense_Sparse
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
make test verify-isa
.venv/bin/python scripts/run.py --profile smoke --out results/smoke_01
~~~

Keep the laptop on AC, choose one Windows power mode, close heavy background workloads, and use the same conditions throughout. Note any WSL processor cap. Check the planned counts, then run the full profile **once**. Five trials are built in. Replace the quoted note with the conditions you actually used.

~~~bash
.venv/bin/python scripts/run.py --profile full --plan-only
.venv/bin/python scripts/run.py --profile full --out results/full_01 --note "AC power, Windows power mode ___, background load ___"
~~~

The runner automatically builds the native executable, checks guest thread placement and correctness, saves each measurement, then generates the tables and figures. A six-core full run has 212 matrix/conversion configurations and four bandwidth configurations, repeated five times. Default measurement windows have a lower bound of 43.2 seconds across all timed trials alone. Generation, validation, process startup, warm-up, timing overshoot and plotting add wall time. Progress is printed every 20 new measurements within each trial.

**Resume.** Repeat the identical command for an interrupted run. Completed JSON trial files are reused. A changed source tree, binary, host configuration, or command settings require a fresh output directory. A completed measurement set can be reanalyzed directly. To view the figures and report in Windows:

~~~bash
.venv/bin/python scripts/analyze.py results/full_01
explorer.exe "$(wslpath -w results/full_01/figures)"
~~~

To paste plots automatically into a **new copy** of the supplied Word draft:

~~~bash
.venv/bin/python -m pip install python-docx
.venv/bin/python scripts/insert_figures.py results/full_01 --out A2_Report_with_Figures.docx
~~~

Open that copy, replace the bracketed text, and fill the tables with the full run values. You can also insert the PNGs manually. Use the smoke profile only to verify setup.

## Experiments

Dimensions are M × K × N. Both kernels see the same A and B for a given shape, density, pattern and trial. Density is nnz/(MK). A 0.1% density matrix is 99.9% sparse. The sorted CSR representation contains FP32 values and 32-bit row pointers/column indices. B and C use FP32.

| Sweep | Full settings | Controlled comparison |
|---|---|---|
| Density, structure and conversion | 384 × 384 × 384 and 768 × 256 × 128. Density 0.1, 0.3, 1, 3, 5, 10, 20, 30, 40, 50, 65, 80 and 100%. Random and cyclic band. | Row-major SIMD, top thread count, tile 64. Conversion uses one worker. |
| SIMD and threading | 384³ and 16³, 5% random. Dense and CSR, scalar and AVX2, 1, 2, 4 and up to 6 workers. | For each format and size, divide scalar one-thread time by the matching trial time. |
| Cache/working set | K = N = 64. M = 8, 32, 128, 512, 2,048, 8,192, 32,768, 131,072. | One worker, SIMD, 5% random, tile 64. Footprint counts the active representation, allocated B and C. |
| Layout | 768 × 256 × 128, 5% random. Row-major vs. column-major B and C. | Same scalar traversal, one worker, tile 64. Tests the penalty/benefit of changing storage under a fixed loop order. |
| Tiling | 384³, 5% random. Off and widths 16, 64, 256. | Same SIMD mode and top thread count. Dense tiling includes a 64-element reduction block when enabled. CSR tiles output columns. |
| Bandwidth | Three 32 MiB vectors, one streaming triad, every thread count. | 96 MiB total; 12 useful bytes per output element. Matching-thread median defines the bandwidth slope. |
| Failure case | Strided layout, tiling, tiny threaded shapes, or conversion on one multiply. | Look for speedup below 1 and inspect paired dispersion and absolute times. |

Matched cases across sweeps are measured once per trial and carry multiple group labels. The exact configuration list is in manifest.json. Fixed row counts differ by at most one. Random selects distinct columns without replacement in each row. The cyclic band uses consecutive columns starting near the scaled diagonal and wraps. Both patterns have identical row counts at the same shape/density. This isolates locality from row imbalance. Randomness changes across trials, preserving paired comparisons within each trial.

## Implementation and timing

- **src/kernels.cpp** contains a two-pass dense-to-CSR converter, blocked dense GEMM, CSR SpMM, and scalar/AVX2 updates. Dense visits every A entry. CSR indexes rows of B only for stored entries. Row-major SIMD broadcasts one A value across eight adjacent output columns, uses an explicit FP32 FMA and handles the tail with scalar arithmetic. The compiler flags in the Makefile disable automatic vectorization and scalar contraction. The reference uses an independent FP64 dot product. No BLAS is required.
- **src/main.cpp** generates matched data, runs correctness checks and times complete multiplies. Output initialization, OpenMP entry/exit and barriers are timed. Input generation, CSR construction, layout preparation and validation are outside kernel timing. Conversion has its own timed path that includes counting, allocation and filling. The fresh object is checked and destroyed outside the timed interval. Conversion reuses the allocator in a warm process.
- **scripts/run.py** randomizes case order within each trial, assigns trial-specific seeds and records timings. Each configuration starts a new process. One untimed multiply precedes a batch of complete calls timed with a monotonic wall clock. Each trial records elapsed batch time divided by repetitions. A long single call can exceed the 40 ms target. Conversion times each construction separately. Input placement, page cache state, and clock frequency can vary.
- **scripts/analyze.py** computes trial medians, linearly interpolated quartiles, paired speedups and measured brackets. It reads the exported CSVs and manifest, so figures can be regenerated without running kernels. GFLOP/s is based on each algorithm's executed mathematical work. Compare runtime or paired speedup across formats.
- **Threading.** Static OpenMP scheduling assigns disjoint four-row blocks. The runner selects one allowed CPU per guest-reported package/core when available, up to six by default, and records observed worker CPU IDs. Guest topology can differ from physical placement on Windows. If needed, pass ordered IDs from the allowed guest set using e.g. `--cpu-list 0,2,4,6,8,10` **only if those IDs fit your machine**. Use `--cores 4` if only four cores are available. A single visible worker permits scalar/SIMD comparisons, but cannot demonstrate multithread scaling.

## Output and interpretation

| File under results/full_01 | What to use |
|---|---|
| manifest.json, placement.json, validation.txt | Configuration, toolchain, source and binary hashes, seed, environment note, guest CPU placement and correctness result. |
| raw.csv, bandwidth.csv, trials/*.json | All matrix/conversion and triad trial timings, iteration counts and measured bandwidth. JSON files are restart checkpoints. |
| processed/summary.csv | Kernel time in seconds, quartiles, validated sample errors, work, bytes, GFLOP/s and footprint for every configuration. |
| processed/density_pairs.csv, crossovers.csv | Actual density, kernel and one-use speedups, dispersion, all observed winner switches, and conversion reuse thresholds. |
| processed/speedups.csv, checkpoints.csv | Effects vs. a scalar one-thread baseline within each format, and matched optimization candidates with actual gains/losses. |
| processed/bandwidth.csv, roofline.csv | Triad GB/s and trial quartiles, intensity, modeled ceiling, modeled region and achieved fraction. |
| figures/01_density.png through 06_conversion.png | Density, SIMD/threading, working set, roofline, layout/tiles, and conversion/reuse. |
| report/A2_Report.docx | Editable report. Each marked figure slot names its generated PNG. |

For a crossover the horizontal bracket uses adjacent measured densities with opposite winners, based on median paired dense/CSR time. The optional estimate linearly interpolates this ratio to 1 on the **linear density scale**. An endpoint ratio IQR containing 1 flags uncertainty. No switch, a sampled tie and multiple switches are explicitly retained. A switch cannot be ruled out between unsampled densities.

Conversion reuse assumes the same A and repeated similar products. Let D, S and Q denote dense time, CSR time and conversion time. For a strict win, Q + R×S < R×D. The estimator uses the median paired (D − S) for savings and median Q for the up-front cost. The smallest integer is floor(Q/savings)+1 when savings are positive, otherwise “never.” One-use speedup is the median of paired D/(Q+S). Medians of ratios need not equal ratios of displayed median times.

The roofline compares achieved GFLOP/s to min(32 × base GHz × threads, measured triad GB/s × modeled FLOP/byte). It counts each matrix value or index once per multiply, one logical output write, and for CSR only B rows referenced at least once. Cache-line overfetch, write allocation, repeated fetches, and speculative traffic are excluded. The working-set plot counts the *whole* allocated B. Small, warm matrices can remain cached. Turbo can exceed the nominal base-clock estimate. A point above the model is a reason to inspect those assumptions. It is possible for dense GEMM to deliver higher GFLOP/s and still take longer because it operates on every zero.

## Reproducibility and GitHub

Set the full run command, run date and operator note in the report. For the GitHub item, copy this project into your course repository, keep the source and small raw/processed tables with the report, and record the commit permalink. Add the files to your own chosen repository when ready. By default .gitignore excludes the binary, virtual environment, temporary trial files and result directory. Explicitly include the selected full-run evidence from this project directory, for example:

~~~bash
git add Makefile .gitignore README.md requirements.txt src scripts report
git add -f results/full_01/{manifest.json,placement.json,validation.txt,raw.csv,bandwidth.csv}
git add -f results/full_01/{processed,figures}
~~~

The raw CSVs plus manifest are sufficient to regenerate the plots. Keep the trials directory locally if you want to resume. If an ISA check fails after switching compiler versions, inspect build/disassembly.txt for packed 256-bit FMA in the two SIMD workers and scalar multiply/add in the scalar workers. Run `make clean` and rebuild after changing toolchains. Report any changes to generated code, timing settings or data interpretation in the AI-use note.
