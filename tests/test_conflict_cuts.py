from unittest import TestCase

from loopinv import conflict_cuts as cuts
from loopinv.chc import parse_chc
from loopinv.delta_partition import DeltaPartitioned
from loopinv.ice import Budget
from loopinv.separators import Bound, Clause
from loopinv.zone_refinement import attempt
from tests.test_chc_paths import P, Q, X, SAFE, collect


class CutTests(TestCase):
    def setUp(self):
        self.p = parse_chc(SAFE)
        self.b = DeltaPartitioned(self.p.loop, (0,), {}, {})
        self.stats = dict(ranked_options=0)
        self.budget = Budget(3000)

    def test_rounded_side(self):
        bit = Clause((Bound(1, None, 0),), "bit")
        self.assertFalse(cuts.excludes(self.b, bit, {P, Q}, X))
        self.assertTrue(cuts.excludes(self.b, bit, {P, (0, 1, 2)}, X))
        self.assertFalse(cuts.excludes(self.b, bit, {X}, X))
        self.assertTrue(cuts.excludes(self.b, bit, {(0, 1, 1)}, X))

    def test_use_control_bit(self):
        score, c = cuts.best(self.b, [({(0, 1, 1)}, X), ({(0, 1, 2)}, Q)],
                             self.budget, self.stats)
        self.assertEqual(c.kind, "bit")
        self.assertEqual(score[0], 2)

    def test_cut_and_both_sides(self):
        _, c = cuts.best(self.b, [({P, Q}, X)], self.budget, self.stats)
        self.assertTrue(cuts.excludes(self.b, c, {P, Q}, X))
        self.assertGreater(self.stats["ranked_options"], 0)
        self.b.splits[(0,)] = [c]
        for point in (P, Q):
            self.b.admit(point)
        self.assertTrue(all(self.b.includes(p) for p in (P, Q)))
        self.assertFalse(self.b.includes(X))

    def test_path_validation(self):
        for bug in (False, True):
            p = parse_chc(SAFE+"(assert (=> (R false false 0) (R true false 7)))") if bug else self.p
            stats = {}
            result = attempt(p.loop, collect(p), self.budget, stats, "conflict")
            if bug:
                self.assertIsNone(result)
                self.assertEqual(stats["halt"], "feasible path")
            else:
                p.check_invariant(result[1])
                self.assertGreater(stats["ranked_options"], 0)
