# Development verification

Verified with GCC 13.3.0 on Linux x86-64. This verifies the implementation and
workflow; it does not establish performance on the target Ryzen/WSL laptop.
Clang flag support is implemented but Clang was not available in this environment.

- All four variants compiled without warnings after the final changes.
- The full correctness matrix passed 6,912 configurations, including all six
  implemented loops, both types, short/vector-boundary sizes, every supported
  stride, shifted starts, alternating-sign reductions, guard regions and halos.
- Invalid sizes, strides, shifts, sample counts, nonfinite timing values,
  unknown kernels/types and malformed integers were rejected.
- Four analytic tests passed for operation/byte counts, known bootstrap ratios,
  fixed-footprint stride controls and required kernel/type sweep coverage.
- The combined run_all.sh smoke workflow passed through build, tests, evidence,
  affinity-controlled measurements, processing and all nine PNG/PDF figure groups.
- The unavailable-counter path and roofline qualification branches were checked.
  A hypothetical manual cache override was used solely to exercise the qualified
  plotting branch; it is not a machine specification or submission result.
- Native calibration disassembly/object symbols were checked to ensure the scale
  loop was not replaced by a libc memcpy call.
- The six-page Word report was rendered and every page visually reviewed,
  including tables and editable mathematical equations.

Development benchmark measurements and charts are excluded from the deliverables.
Run the full profile on the laptop and retain its own data and build evidence.
