# SIMD Advantage Profiling

Advanced Computer Systems Project 1

Author [ADD NAME]    Date [ADD DATE]    Repository [ADD URL]

## 1 Purpose and target system

This study measures when compiler-generated SIMD improves four numerical kernels and when cache capacity, memory traffic or reduction dependencies limit that improvement. It compares matched scalar and vector builds, sweeps working sets across cache levels, and separates the effects of data type, alignment, tails and stride. The conclusions will be based on laptop measurements and per-loop compiler evidence.

[ADD ABSTRACT RESULTS: summarize the strongest measured speedup, where gains compress, and the verified negative example in three sentences.]

The target is an AMD Ryzen 5 PRO 7530U running x64 Windows 11 with Linux under WSL. AMD identifies the processor as Zen 3 with six cores, twelve threads, a 2.0 GHz base clock, up to 4.5 GHz boost, 3 MB aggregate L2 and 16 MB L3; AVX2 and FMA3 are listed extensions [1]. The experiment uses one CPU thread. Radeon graphics are outside this CPU SIMD study. The nominal base clock is an input to an estimate, not a measured run frequency.

| Methodology item | Recorded value or evidence |
|---|---|
| Host and guest | Windows 11 x64; [ADD WSL version and Linux distribution/kernel] |
| CPU and ISA | Ryzen 5 PRO 7530U; [ADD exposed flags and observed vector widths] |
| Cache hierarchy | [ADD per-core L1 data/L2 and shared L3 sizes; source and override] |
| Compiler | [ADD GCC or Clang version from build.json] |
| Power and frequency | [ADD AC/battery, Windows power mode, available policy and frequency observations] |
| SMT and affinity | [ADD SMT visibility, selected vCPU, sibling and background activity] |
| VM limits | [ADD WSL memory/vCPU limits and whether memory pressure occurred] |

The runner captures guest-visible CPU, cache, affinity and counter information in environment.json. Host power mode and WSL limits are supplied as notes. If guest cache or frequency information is unavailable or inconsistent, the report identifies that limitation and any manual cache override. Aggregate L1/L2 capacity is not used as a per-core cache boundary [1, 4].

<!-- PAGE -->

## 2 Kernels and build design

SAXPY uses float32; AXPY is the same operation with float64. Both update y in place. Multiplication writes a separate output. The stencil writes N interior outputs from N+2 inputs, with coefficients 0.25, 0.5 and 0.25. Input/output arrays never alias. A temporal scale supplies a separate single-thread bandwidth calibration.

| Kernel | Operation | FLOP/output | Useful bytes/output | DRAM model bytes/output |
|---|---|---|---|---|
| SAXPY or AXPY | y = 0.125x + y | 2 | 3s | 3s |
| Dot product | sum of x times y | 2 | 2s | 2s |
| Multiplication | z = x times y | 1 | 3s | 4s |
| Three point stencil | weighted three input neighbors | 5 | 4s | approximately 3s |
| Temporal scale | y = 1.25x | 1 | 2s | 3s |

Here s is 4 bytes for float32 and 8 bytes for float64. Useful bytes count source-level accesses. The DRAM model assumes temporal stores, write allocation and eventual writeback; stencil inputs are reused between neighboring outputs. Halo traffic is included in the script. FLOP counts describe the source algorithm, even if compiler algebra reduces executed arithmetic.

| Variant | Target flags | Vectorization | Comparison baseline |
|---|---|---|---|
| scalar | -march=x86-64 -mtune=generic | Disabled | Reference for generic |
| generic | -march=x86-64 -mtune=generic | Compiler chosen | scalar |
| scalar_native | -march=native | Disabled | Reference for native |
| native | -march=native | Compiler chosen | scalar_native |

All primary kernel objects use -O3 -ffast-math -ffp-contract=off. Scalar builds explicitly disable loop and SLP vectorization. Compiler reports and kernel-only disassembly are retained. The ordinary -O2 harness is a separate translation unit; LTO is disabled. This prevents the caller from deleting repeated kernels. Full commands and target macros are archived [2, 3]. Comparing native with scalar_native isolates SIMD more closely than comparing differently targeted binaries. Generic versus native also reflects ISA and tuning choices.

Fast math permits reassociation, including dot-product reduction reordering. FMA contraction is disabled in every variant to keep fusion from confounding the comparison. A second dot implementation uses -fno-fast-math and ordered summation in every build. It tests a dependence that can resist reduction vectorization, while preserving the same mathematical operation [2].

<!-- PAGE -->

## 3 Measurement and validation

Arrays are allocated on 64-byte boundaries. An aligned path tells the compiler that this promise holds; shifted paths make no false promise. Strides 1, 2, 4 and 8 have specialized loops. N always denotes logical outputs, so padding, input halos and shift offsets do not change the reported work.

Before timing, each configuration is checked against compensated long-double references. Elementwise tolerances scale with rounding precision. Dot-product validation uses a conservative forward-error bound based on N, unit roundoff and the sum of absolute products. Actual error and the bound are saved; the bound can be loose for large float32 reductions. Guard regions, stride holes, unchanged inputs and stencil halos are checked. Separate tests cover short lengths, vector boundaries, shifts and alternating-sign reductions. Finite normal binary fractions provide deterministic inputs; exceptional IEEE values are outside this study.

Each timed case performs warm-up, calibrates a batch toward 100 ms, and collects seven batches in the full profile. Initialization, allocation, reference checks and checksums are outside the wall-time interval. SAXPY y is reset before each sample and then updated repeatedly within the batch. Other kernels reuse fixed inputs. This measures steady-state reuse rather than cold first-touch cost. Case order and build-block order are randomized with seed 7530. Samples within a build remain consecutive, so host thermal drift is still possible.

| Study | Full profile settings |
|---|---|
| Locality | Four kernels, both types; approximately 4 KiB to 64 MiB active footprints in powers of two |
| Alignment | Multiply; N = 256, 8192, 262144; start shifts 0, 1, 3, 7 elements |
| Tails | Multiply; N = 16, 64, 256, 4096 plus remainders 0 through 8 |
| Stride | Multiply; stride 1, 2, 4, 8; fixed logical N and separately fixed padded footprint |
| Negative case | Strict ordered dot at N = 4096 and 262144, both types |
| Bandwidth | Largest temporal scale, both types; qualify only with footprint at least four times LLC |

Runtime is the batch duration divided by iterations. Throughput is algorithmic FLOPs or useful bytes divided by runtime. Median, interquartile range, sample standard deviation and coefficient of variation quantify variability. Speedup is matched scalar median divided by vector median, with an unpaired 95 percent bootstrap interval from 2000 resamples. These intervals assume resampleable batches and may understate drift between build blocks.

User-space core cycles are collected around a timed batch through perf_event_open if the guest permits it. Cycles per element divide those counts by iterations times N. Otherwise the field is unavailable; serialized RDTSCP supplies separately labeled reference ticks. TSC ticks and seconds times nominal GHz are not measured core cycles. Optional perf process totals include setup and calibration and are used only as an audit [6].

<!-- PAGE -->

## 4 Performance and vectorization evidence

[ADD FIGURES 01 AND 02: speedup and useful throughput versus active working set. Keep axes, cache markers, legend and uncertainty visible.]

| Kernel and type | Representative footprint | Scalar time | Native time | Speedup and 95 percent interval |
|---|---|---|---|---|
| [ADD kernel/type] | [ADD KiB or MiB] | [ADD seconds] | [ADD seconds] | [ADD ratio and interval] |
| [ADD kernel/type] | [ADD KiB or MiB] | [ADD seconds] | [ADD seconds] | [ADD ratio and interval] |
| [ADD kernel/type] | [ADD KiB or MiB] | [ADD seconds] | [ADD seconds] | [ADD ratio and interval] |

[ADD LOCALITY INTERPRETATION: identify transitions near the observed L1 data, L2 and LLC boundaries. Compare the scalar and native plateaus and the useful bandwidth trend. Explain whether compressed gains coincide with a bandwidth ceiling. Use active padded footprint, not N alone, and identify noisy or anomalous points.]

The scalar build may use scalar SSE or AVX instructions. Register names alone do not establish SIMD. Evidence must connect packed arithmetic to the chosen kernel loop and its back-edge. A packed multiply in an ordered dot does not prove that its reduction is vectorized. The evidence index is a search aid; the full compiler report and function disassembly establish the runtime path.

| Kernel path | Compiler evidence | Instruction and width evidence | Tail or alignment handling |
|---|---|---|---|
| SAXPY aligned stride 1 | [ADD file and source lines] | [ADD packed operation and lanes] | [ADD evidence] |
| Dot relaxed stride 1 | [ADD file and source lines] | [ADD reduction structure and width] | [ADD evidence] |
| Multiply aligned stride 1 | [ADD file and source lines] | [ADD packed operation and lanes] | [ADD evidence] |
| Stencil aligned stride 1 | [ADD file and source lines] | [ADD packed operation and width] | [ADD evidence] |

[ADD EVIDENCE EXCERPT: include a short compiler message and a few instructions from at least one vector loop, plus contrasting scalar evidence. Explain how source lines, stride specialization and aligned/shifted branches identify the measured path. Record FMA absence or presence rather than assuming it.]

[ADD CYCLE OBSERVATION: report core cycles/output for a representative case if available. Otherwise state that PMU cycles were unavailable and present reference ticks with their correct label.]

<!-- PAGE -->

## 5 Alignment stride data type and roofline

[ADD FIGURES 03 THROUGH 06 or concise selections: show alignment shifts, vector remainders, both stride controls and the float32/float64 comparison.]

[ADD ALIGNMENT AND TAIL FINDINGS: quantify a shifted/aligned runtime ratio at fixed N and a remainder/multiple ratio near the same base length. Connect the costs to inspected unaligned loads, loop setup, scalar epilogues or masking. Small-loop function and dispatch overhead may dominate; a remainder also changes N and should not be treated as pure overhead.]

[ADD STRIDE FINDINGS: quantify useful bandwidth and speedup changes from stride 1 to 8. Compare fixed-N results with fixed-footprint results to distinguish wasted cache-line utilization from capacity changes. Inspect shuffle/gather/scalar paths. The traffic estimate uses min(64, stride times s) bytes of delivered line capacity per logical stream element; real prefetch behavior can differ.]

[ADD DATA TYPE FINDINGS: compare cache-resident and DRAM cases. A 256-bit vector holds eight float32 or four float64 values. Larger float64 footprints alter cache residence at the same N; matched-budget plots control capacity approximately but use different N. Explain operation cost and arithmetic intensity as well as lane count.]

The roofline uses algorithmic FLOPs divided by modeled DRAM traffic [5]. Native temporal-scale throughput supplies an attainable single-thread bandwidth calibration. The scale model counts one input read, one output write allocation and one output writeback. This is an estimate from a benchmark and traffic assumptions, not a measurement of DRAM transaction bytes. Cache-resident points are excluded from the DRAM comparison.

EQ: I = F / Q
EQ: Pbound = min(Ppeak, B times I)
EQ: Ppeak = f times U times L times 2

F is algorithmic work, Q is modeled traffic, B is the calibrated modeled GB/s, f is assumed GHz, U is assumed FMA units and L is lanes per vector. The default model assumes f = 2.0, U = 2 and 256-bit vectors, giving an estimated single-core ceiling of 64 GFLOP/s for float32 or 32 for float64. These are model inputs, not results. The tested kernels disable contraction, so the FMA ceiling can exceed what their instruction mix can attain. Repeat the calculation with another justified clock to assess sensitivity.

[ADD FIGURE 07 AND ROOFLINE CALCULATION: insert measured B, chosen kernel/type/N, F, Q, I, measured P, bound and fraction of bound. State whether the evidence supports a memory or compute constraint. Explain any apparent bound violation through cache residence, clock uncertainty, traffic assumptions or calibration differences.]

<!-- PAGE -->

## 6 Negative example limitations and conclusion

The strict dot is deliberately compiled with ordered floating-point summation. A loop-carried sum dependence can prevent a packed reduction or leave scalar accumulation after packed multiplication. This is a candidate failure case, not a predetermined measured outcome. A second candidate is a verified vector loop whose DRAM-sized speedup is small because arithmetic and memory transfer compete for the same limiting bandwidth.

[ADD FIGURE 08 AND NEGATIVE CASE: name the actual case, quote its compiler/disassembly evidence, report its speedup and uncertainty, and connect the observation to reduction semantics or bandwidth. If the strict case vectorizes or accelerates substantially, use the verified DRAM example instead.]

WSL affinity pins a guest CPU and does not guarantee exclusive use of a host core. Boost, host scheduling, thermal limits, SMT activity and memory pressure can vary between blocks. Guest cache/frequency/PMU information may be unavailable. A single-run bootstrap does not measure day-to-day reproducibility. Small kernels include dispatch overhead; warm reuse excludes cold faults. Large float32 dot error bounds are conservative. Traffic modeling assumes 64-byte lines and temporal write allocation, while actual prefetch, cache eviction and store policy require counters or additional experiments to resolve.

[ADD CONCLUSION: state where SIMD helped most, where gains compressed, the verified limiting mechanism, the strongest anomaly and the practical lesson. Tie each conclusion to a figure or evidence excerpt.]

## AI assistance and reproducibility

AI assistance was used to generate implementation code, experiment scripts and this report draft. Performance claims must be filled from the actual laptop run. [ADD personal verification, modifications and disclosure required by the course.] The final repository includes source, build/run commands, raw samples, processed tables, plotting scripts, machine notes and the cited compiler/disassembly evidence.

## References

[1] AMD. Ryzen 5 PRO 7530U specifications. amd.com/en/support/downloads/drivers.html/processors/ryzen-pro/ryzen-pro-7000-series/amd-ryzen-5-pro-7530u.html. Accessed 12 October 2026.

[2] GCC. Optimize Options. gcc.gnu.org/onlinedocs/gcc/Optimize-Options.html. Accessed 12 October 2026.

[3] GCC. Developer Options and optimization diagnostics. gcc.gnu.org/onlinedocs/gcc/Developer-Options.html. Accessed 12 October 2026.

[4] Microsoft. Advanced settings configuration in WSL. learn.microsoft.com/en-us/windows/wsl/wsl-config. Accessed 12 October 2026.

[5] Williams S, Waterman A, Patterson D. Roofline an insightful visual performance model for multicore architectures. Communications of the ACM 52(4), 2009, 65 to 76. doi.org/10.1145/1498765.1498785.

[6] Linux kernel. perf stat documentation. git.kernel.org/pub/scm/linux/kernel/git/torvalds/linux.git/tree/tools/perf/Documentation/perf-stat.txt.
