# Start here

This package is for **Cache and Memory Performance Profiling, Project 2**, not the earlier SIMD project.

1. Extract the whole folder into your WSL2 Linux home directory.
2. Follow README.md to install the prerequisites and run the smoke check.
3. Collect the full experiments with five repetitions, then run the analysis script.
4. Open report/Cache_Memory_Report.docx and fill the marked result sections using the generated figures and tables.
5. Use report/RESULTS_GUIDE.md and report/RUBRIC_MAP.md to check the submission.

The methods, code, analysis scripts, theoretical discussion, limitations, pitfall experiment and AI disclosure are prepared. No actual laptop results have been inserted. All six automated test cases and a complete small-footprint workflow were checked in a Linux development environment. Hardware-event and explicit huge-page availability must still be checked in your WSL installation.

Quick commands after installing build-essential, python3 and python3-venv:

```bash
bash scripts/setup_wsl.sh
.venv/bin/python scripts/run.py --profile smoke --trials 2 --ms 30 --out results/smoke_01
.venv/bin/python scripts/analyze.py results/smoke_01
.venv/bin/python scripts/run.py --profile full --trials 5 --ms 250 --out results/full_01
.venv/bin/python scripts/analyze.py results/full_01
```

Use a fresh output directory for a new run. Do not use the smoke measurements as report data. If WSL cannot provide hardware counters, the report explains which measured counter requirements remain unfulfilled and how to document or obtain the missing evidence.
