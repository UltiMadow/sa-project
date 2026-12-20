from time import monotonic
from unittest import TestCase
import z3

from loopinv import verify
from loopinv.context_flow import ContextFlow, factored
from loopinv.chc import parse_chc
from loopinv.ice import Budget
from loopinv.context_repair import repair
from tests.test_chc_paths import SAFE, collect


class FlowTests(TestCase):
    def test_shared_factors_preserve_nested_disjunction(self):
        a,b,c,d = z3.Bools("a b c d")
        raw = [z3.And(a,b,c), z3.And(a,b,d), z3.And(a,b,z3.Or(c,d)), z3.And(a,d)]
        stats = {}
        candidate = factored(raw, Budget(1000), stats)
        solver = z3.Solver()
        solver.add(z3.Or(*raw) != candidate)
        self.assertEqual(solver.check(), z3.unsat)
        self.assertLess(stats["printed_atoms"], stats["raw_atoms"])

    def test_width_requires_live_progress(self):
        b, p, wall = Budget(1000), Budget(3000), Budget(6000)
        flow = ContextFlow.start(b,p,wall,{})
        self.assertEqual(flow.expand(),48)
        for i in range(8):
            flow.candidate(i)
            flow.record((i,),i+1,192)
        self.assertEqual(flow.expand(),80)
        b.deadline = monotonic()-1
        self.assertEqual(flow.expand(),80)
        self.assertFalse(flow.record((9,),512,192))
        self.assertLess(b.deadline,monotonic())

    def test_local_split_rechecks_on_source(self):
        p = parse_chc(SAFE)
        s = {}
        proof = repair(p.loop,collect(p),Budget(2000),s,verify.LOCAL_FLOW)
        self.assertTrue(proof)
        p.check_invariant(proof[1])
        self.assertGreaterEqual(s["restarts"],1)
        self.assertEqual(s["cuts"][0][1],"existing")

    def test_real_bug_does_not_become_an_invariant(self):
        p = parse_chc(SAFE+"(assert (=> (R false false 0) (R false false 1)))")
        self.assertIsNone(repair(p.loop,collect(p),Budget(2000),{},verify.LOCAL_FLOW))
        for name in verify.MIXED_PROFILES:
            r = verify.solve(p.loop,name,timeout_ms=3000)
            self.assertEqual(r["status"],"VIOLATED")
            p.check_trace(r["trace"])
