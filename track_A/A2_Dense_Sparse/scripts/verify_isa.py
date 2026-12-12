"""Verify the outlined OpenMP workers in the GCC build."""
import re
import sys
from pathlib import Path

workers = {}
active = None
for line in Path(sys.argv[1]).read_text().splitlines():
    if re.match(r'^[0-9a-f]+ <', line):
        match = re.search(r'kernel<(true|false), (true|false), (true|false)>.*omp_fn', line)
        active = match.groups() if match else None
        if active:
            workers.setdefault(active, [])
    elif active:
        workers[active].append(line)

if len(workers) != 6:
    sys.exit("Could not identify all six GCC workers. Inspect build/disassembly.txt.")
for (csr, simd, column), lines in sorted(workers.items()):
    body = '\n'.join(lines)
    packed = bool(re.search(r'\bv(?:fmadd\w*|mul|add)ps\b', body))
    ymm_fma = bool(re.search(r'\bvfmadd\w*ps\b[^\n]*%ymm', body))
    scalar = bool(re.search(r'\bvmulss\b', body))
    if (simd == 'true' and not ymm_fma) or (simd == 'false' and (packed or not scalar)):
        sys.exit(f"Unexpected arithmetic in csr={csr} simd={simd} column={column}")
    print(f"PASS csr={csr} simd={simd} column={column}")
