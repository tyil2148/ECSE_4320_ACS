"""Independent checks using hand-computable values, without laptop timing data."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from analyze import effects, quartile
from design import MODES, SIZES_KIB, make_plan
from environment import choose_pair


class DesignTests(unittest.TestCase):
    def test_plan(self):
        pair = [2, 5]
        p = make_plan(8, pair, 7530)
        self.assertEqual(p, make_plan(8, pair, 7530))
        self.assertNotEqual(p, make_plan(8, pair, 7531))
        self.assertEqual(len(p), 128)
        cells = {(s, m) for s in SIZES_KIB for m in MODES}
        for b in range(1, 9):
            block = [c for c in p if c["block"] == b]
            self.assertEqual({(c["set_kib"], c["mode"]) for c in block}, cells)
            self.assertTrue(all([c["cpu_a"], c["cpu_b"]] ==
                                (pair if b % 2 else pair[::-1]) for c in block))

    def test_paired_effect(self):
        # Block 1 gains are 2 and 1; block 2 gains are 3 and 3.
        # The two interaction ratios are therefore 1/2 and 1.
        rows = []
        for b, (small_gain, large_gain) in enumerate([(2, 1), (3, 3)], 1):
            for s in SIZES_KIB:
                packed = 2 if b == 1 else 10
                spread = packed * (small_gain if s == SIZES_KIB[0] else large_gain)
                for m, v in (("packed", packed), ("spread", spread),
                             ("solo", 4 if s == SIZES_KIB[0] else 2), ("default", spread)):
                    rows.append(dict(block=b, set_kib=s, mode=m, gib_s=v))
        raw, summary = effects(rows)
        i = [r["ratio"] for r in raw if r["effect"] == "interaction_large_over_small"]
        self.assertEqual(i, [.5, 1.])
        last = next(r for r in summary if r["effect"] == "interaction_large_over_small")
        self.assertEqual([last[k] for k in ("median", "q1", "q3", "blocks_below_one")],
                         [.75, .625, .875, 1])
        self.assertTrue(all(r["ratio"] == 1 for r in raw if r["effect"] == "spread_over_default"))
        self.assertTrue(all(r["ratio"] == 2 for r in raw if r["effect"] == "solo_small_over_large"))
        self.assertEqual(quartile([5], .25), 5)

    def test_pair_selection(self):
        def row(cpu, core):
            return dict(cpu=cpu, core=core, package="0", caches=[])
        cpus = [0, 3, 4]
        rows = [row(0, "0"), row(3, "0"), row(4, "1")]
        self.assertEqual(choose_pair(cpus, rows, None)[0], [0, 4])
        self.assertEqual(choose_pair(cpus, rows, [3, 0])[0], [3, 0])
        with self.assertRaises(ValueError):
            choose_pair(cpus, rows, [0, 2])
        with self.assertRaises(ValueError):
            choose_pair([3], [rows[1]], None)


if __name__ == "__main__":
    unittest.main()
