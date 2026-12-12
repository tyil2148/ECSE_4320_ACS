"""Exercise the data path with known byte counts, times and PMU records."""
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from analyze import read_run
from design import GIB, MIB, make_plan, write_json


class MeasurementTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.out = Path(self.temp.name)
        (self.out / "raw").mkdir()
        config = dict(schema=1, blocks=1, pair=[2, 5], allowed=[2, 5, 9],
                      work_mib=1024, warm_mib=128)
        write_json(self.out / "config.json", config)
        self.plan = make_plan(1, config["pair"], 0)
        write_json(self.out / "plan.json", self.plan)
        self.records = {}
        for c in self.plan:
            targets = {"solo": [2], "packed": [2, 2], "spread": [2, 5],
                       "default": [-1, -1]}[c["mode"]]
            size = c["set_kib"] * 1024
            workers = []
            for i, target in enumerate(targets):
                observed = 9 if target == -1 else target
                workers.append(dict(id=i, target=target, mask_count=3 if target < 0 else 1,
                                    first_cpu=observed, last_cpu=observed, set_bytes=size,
                                    bytes=GIB, passes=GIB // size, warm_passes=128*MIB // size,
                                    actual=7, expected=7, start_delay_ns=0, finish_ns=2_000_000_000,
                                    cpu_ns=1_000_000_000, nivcsw=2, nvcsw=0, minflt=0, majflt=0,
                                    perf_state="ok", perf_errno=0, miss_count=90,
                                    perf_enabled_ns=100, perf_running_ns=90))
            path = self.out / "raw" / f"trial_{c['trial']:04d}.json"
            record = dict(**c, wall_ns=2_000_000_000, workers=workers)
            self.records[c["set_kib"], c["mode"]] = path, record
            write_json(path, record)

    def test_common_wall_and_counter_coverage(self):
        path, row = self.records[8, "spread"]
        _, trials, _ = read_run(self.out)
        t = next(t for t in trials if t["trial"] == row["trial"])
        self.assertEqual((t["gib_s"], t["cpu_equivalents"], t["invol_switches_per_gib"]),
                         (1., 1., 2.))
        self.assertEqual(t["misses_per_gib"], 100.)
        row["workers"][0].update(perf_state="low_coverage", perf_running_ns=60)
        write_json(path, row)
        _, trials, _ = read_run(self.out)
        self.assertIsNone(next(t for t in trials if t["trial"] == row["trial"])["misses_per_gib"])

    def test_reject_bad_checksum_and_missing_record(self):
        path, row = self.records[8, "packed"]
        row["workers"][0]["actual"] += 1
        write_json(path, row)
        with self.assertRaisesRegex(ValueError, "checksum"):
            read_run(self.out)
        path.unlink()
        with self.assertRaisesRegex(ValueError, "Incomplete"):
            read_run(self.out)
