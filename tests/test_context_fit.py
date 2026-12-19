from unittest import TestCase
import z3

from loopinv import separators
from loopinv.chc import parse_chc
from loopinv.ice import Budget
from loopinv.contexts import Regions
from tests.test_chc_paths import SAFE, P,Q,X


class SeparatorTests(TestCase):
    def setUp(self):
        self.loop = parse_chc(SAFE).loop
        self.bank = Regions(self.loop, ())

    def test_pair_has_correct_concrete_and_symbolic_meaning(self):
        options = list(separators.pairs(self.bank,[P,Q,P],X,Budget(500)))
        self.assertEqual(len(options),1)
        c = options[0]
        for point in [P,Q,X,(0,0,-10)]:
            self.assertEqual(c.holds(point),point!=X)
            expr = z3.substitute(c.encode(self.loop.state),*zip(self.loop.state,map(z3.IntVal,point)))
            self.assertEqual(z3.is_true(z3.simplify(expr)),c.holds(point))

    def test_degenerate_and_cross_context(self):
        for points in ([],[X],[P,Q,X]):
            self.assertFalse(list(separators.pairs(self.bank,points,X,Budget(500))))
        with self.assertRaises(ValueError):
            list(separators.pairs(self.bank,[(1,1,0)],X,Budget(500)))

    def test_filter_rejects_counterexample_and_never_returns_unscreened(self):
        p = parse_chc(SAFE+"(assert (R false false 1))")
        stats = {}
        candidates = list(separators.pairs(self.bank,[P,Q],X,Budget(500)))
        found = separators.filter_reachable(p.loop,z3.BoolVal(True),candidates,1,Budget(500),stats)
        self.assertIsNone(found)
        self.assertEqual(stats["refutations"],1)
        self.assertEqual(separators.filter_reachable(self.loop,z3.BoolVal(True),candidates,
                                                     2,Budget(500),stats),candidates[0])
        self.assertEqual(stats["probes"],3)

    def test_missing_threshold_and_boolean_projection(self):
        self.bank.bits = (0,)
        found = list(separators.additional(self.loop,self.bank,[P,Q],(0,1,0),Budget(500)))
        self.assertEqual(found[0].kind,"bit")
        found = list(separators.additional(self.loop,self.bank,[(0,0,7)],(0,0,9),Budget(500)))
        self.assertTrue(any(c.text()=="x2<=7" for c in found))
        found = list(separators.additional(self.loop,self.bank,[P,(0,1,7)],(0,0,5),Budget(500)))
        self.assertTrue(any(c.kind=="split" and c.holds(P) and c.holds((0,1,7))
                            and not c.holds((0,0,5)) for c in found))

    def test_partition_relearns_and_certifies(self):
        from loopinv.zone_refinement import attempt
        from tests.test_chc_paths import collect
        p = parse_chc(SAFE)
        for mode in ("zone-raw","zone-pairs","zone-refine"):
            stats = {}
            proof = attempt(p.loop,collect(p),Budget(3000),stats,mode)
            self.assertTrue(proof,stats)
            p.check_invariant(proof[1])
            self.assertEqual(stats["restarts"],1)

    def test_feasible_and_expired_never_prove(self):
        from loopinv.zone_refinement import attempt
        from tests.test_chc_paths import collect
        p = parse_chc(SAFE+"(assert (R false false 1))")
        for ms in (1,3000):
            self.assertIsNone(attempt(p.loop,collect(p),Budget(ms),{},"zone-refine"))
