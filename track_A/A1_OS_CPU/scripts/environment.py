"""Describe what the guest can observe and optionally query the Windows host."""
import base64
import hashlib
import os
import platform
import shlex
import shutil
import subprocess
import sys
from pathlib import Path

from design import ROOT

CPU_SYS = Path("/sys/devices/system/cpu")


def read_file(path):
    try:
        return Path(path).read_text(encoding="utf-8").strip()
    except OSError:
        return None


def capture(command, timeout=12):
    try:
        result = subprocess.run(command, capture_output=True, timeout=timeout, check=False)
        data = result.stdout + result.stderr
        encoding = "utf-16-le" if b"\0" in data[:100] else "utf-8-sig"
        return {"exit": result.returncode, "text": data.decode(encoding, errors="replace").strip()}
    except (OSError, subprocess.TimeoutExpired) as exc:
        return {"exit": None, "text": str(exc)}


def topology(cpu):
    p = CPU_SYS / f"cpu{cpu}"
    caches = []
    for cache in sorted((p / "cache").glob("index*")):
        caches.append({k: read_file(cache / k) for k in
                       ("level", "type", "size", "shared_cpu_list", "coherency_line_size")})
    return dict(cpu=cpu, package=read_file(p / "topology/physical_package_id"),
                core=read_file(p / "topology/core_id"),
                siblings=read_file(p / "topology/thread_siblings_list"), caches=caches)


def choose_pair(allowed, rows, override):
    if len(allowed) < 2:
        raise ValueError("The experiment needs at least two allowed WSL logical CPUs. "
                         "Check taskset -pc $$ and the WSL processor limit.")
    if override is not None:
        if len(set(override)) != 2 or not set(override) <= set(allowed):
            raise ValueError("--cpus must be two distinct CPUs in the allowed guest mask")
        return list(override), "operator-selected guest CPU IDs"

    def llc(row):
        unified = [c for c in row["caches"] if c["type"] == "Unified" and c["level"]]
        if unified:
            return max(unified, key=lambda c: int(c["level"]))["shared_cpu_list"]
        return None

    # Prefer matching guest package and LLC and two distinct reported cores.
    # The names reported by a hypervisor do not establish physical placement.
    best = None
    for i, row in enumerate(rows):
        for other in rows[i + 1:]:
            known = all(t[k] not in (None, "-1") for t in (row, other) for k in ("core", "package"))
            same_package = known and row["package"] == other["package"]
            distinct = known and (not same_package or row["core"] != other["core"])
            shared = same_package and llc(row) is not None and llc(row) == llc(other)
            rank = (distinct, same_package, shared)
            if best is None or rank > best[0]:
                best = rank, [row["cpu"], other["cpu"]]
    rank, pair = best
    return pair, ("distinct guest core IDs; common guest LLC" if all(rank) else
                  "distinct guest core identities" if rank[0] else
                  "two allowed guest CPU IDs; physical relationship unverified")


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def source_files():
    return [ROOT / "Makefile", *sorted((ROOT / "src").glob("*.[ch]")),
            *sorted((ROOT / "scripts").glob("*.py")), ROOT / "scripts/host.ps1"]


def live_state(cpus):
    return {
        "loadavg": read_file("/proc/loadavg"),
        "mem_available": next((s for s in (read_file("/proc/meminfo") or "").splitlines()
                               if s.startswith("MemAvailable:")), None),
        "cpufreq": {str(c): {k: read_file(CPU_SYS / f"cpu{c}/cpufreq" / k)
                            for k in ("scaling_governor", "scaling_cur_freq", "scaling_min_freq",
                                      "scaling_max_freq", "scaling_driver")} for c in cpus},
    }


def metadata(rows, pair):
    windows = {"exit": None, "text": "PowerShell interop unavailable"}
    if shutil.which("powershell.exe"):
        source = (ROOT / "scripts/host.ps1").read_text(encoding="utf-8")
        payload = base64.b64encode(source.encode("utf-16-le")).decode("ascii")
        windows = capture(["powershell.exe", "-NoLogo", "-NoProfile", "-NonInteractive",
                           "-EncodedCommand", payload], timeout=25)
    try:
        import matplotlib
        mpl_version = matplotlib.__version__
    except ImportError:
        mpl_version = None
    return {
        "kernel": platform.uname().release, "machine": platform.machine(),
        "os_release": read_file("/etc/os-release"), "wsl_distro": os.getenv("WSL_DISTRO_NAME"),
        "python": sys.version, "matplotlib": mpl_version,
        "compiler": capture(shlex.split(os.environ.get("CC", "gcc")) + ["--version"]),
        "make": capture(["make", "--version"]), "lscpu": capture(["lscpu"]),
        "scheduler_policy": os.sched_getscheduler(0), "nice": os.getpriority(os.PRIO_PROCESS, 0),
        "taskset": capture(["taskset", "-pc", str(os.getpid())]),
        "topology": rows, "start_state": live_state(pair),
        "smt_active": read_file(CPU_SYS / "smt/active"),
        "smt_control": read_file(CPU_SYS / "smt/control"),
        "thp": read_file("/sys/kernel/mm/transparent_hugepage/enabled"),
        "perf_event_paranoid": read_file("/proc/sys/kernel/perf_event_paranoid"),
        "cpu_quota_v2_root": read_file("/sys/fs/cgroup/cpu.max"),
        "cgroup_membership": read_file("/proc/self/cgroup"),
        "windows": windows,
        "wsl_version": capture(["wsl.exe", "--version"]) if shutil.which("wsl.exe") else None,
        "source_sha256": {str(p.relative_to(ROOT)): sha(p) for p in source_files()},
    }
