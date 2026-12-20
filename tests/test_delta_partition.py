from unittest import TestCase
from loopinv.chc import parse_chc
from loopinv.delta_partition import DeltaPartitioned
from loopinv.ice import Budget
from loopinv.separators import Bound, Clause
from loopinv.zone_refinement import attempt, Partitioned
from tests.test_chc_paths import P, Q, X, Y, SAFE, EXAMPLES, collect


class DeltaTests(TestCase):
    def setUp(self):
        self.p = parse_chc(SAFE)
        self.splits, self.stats = {}, {}
        self.b = DeltaPartitioned(self.p.loop, (0, 1), self.splits, self.stats)
        self.wall = Budget(5000)

    def test_invalidating_blocked_source(self):
        b = self.b
        b.admit(P)
        self.assertFalse(b.includes(X))
        b.admit(Y)
        self.assertFalse(b.includes(X))
        self.assertEqual(self.stats["skipped_sources"], 1)
        b.admit(Q)
        self.assertTrue(b.includes(X))
        b.reset()
        self.assertFalse(b.includes(X))

    def test_changed_guard_and_bounds(self):
        b = self.b
        self.splits[(0, 0)] = [Clause((Bound(2, None, 2),))]
        b.admit(P)
        b.admit(Q)
        old = b.formulas(self.wall)
        b.reset()
        b.admit(P)
        b.admit(Q)
        self.assertEqual(tuple(map(str, b.formulas(self.wall))), tuple(map(str, old)))
        self.assertEqual(self.stats["term_hits"], 2)
        self.splits[(0, 0)] = [Clause((Bound(2, None, 3),))]
        b.reset()
        b.admit(P)
        b.admit(Q)
        self.assertNotEqual(str(b.formulas(self.wall)[0]), str(old[0]))
        self.assertEqual(self.stats["term_hits"], 2)

    def test_seed_refresh(self):
        for split in (False, True):
            if split:
                self.splits[(0, 0)] = [Clause((Bound(2, None, 0),))]
            fresh = Partitioned(self.p.loop, (0, 1), self.splits)
            self.assertEqual(fresh.seed(EXAMPLES, self.wall), self.b.reset().seed(EXAMPLES, self.wall))
            self.assertEqual(fresh.levels, self.b.levels)
            self.assertEqual(self.b.includes(Y), not split)

    def test_original_rules(self):
        for bug in (False, True):
            p = parse_chc(SAFE+"(assert (=> (R false false 0) (R true false 7)))") if bug else self.p
            proof = attempt(p.loop, collect(p), self.wall, self.stats, "delta")
            if bug:
                self.assertIsNone(proof)
            else:
                p.check_invariant(proof[1])
                self.assertGreater(self.stats["vector_hits"], 0)
