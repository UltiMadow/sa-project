"""End-to-end witnessed refinements without inspecting any competition program."""
from bisect import bisect_left
from itertools import product
from unittest import TestCase

from evaluation.context_evidence import analyze
from loopinv import verify
from loopinv.chc import parse_chc
from loopinv.context_affine import LinearRegions, fit, templates, value
from loopinv.context_repair import repair
from loopinv.delta_partition import DeltaPartitioned
from loopinv.ice import Budget, Counterexample
from tests.test_chc_paths import collect


def problem(positives, bad):
    def atom(p):
        return "(R false false "+" ".join(map(str,p))+")"
    decl = "(declare-fun R (Bool Bool"+" Int"*len(bad)+") Bool)"
    facts = "".join("(assert "+atom(p)+")" for p in positives)
    goal = "(assert (=> "+atom(bad)+" false))"
    p = parse_chc(decl+facts+goal)
    history = [Counterexample("initialization", (0,0,*v)) for v in positives]
    history.append(Counterexample("exit",(0,0,*bad)))
    log = collect(p,history)
    if not log["collision"]:
        raise AssertionError("fixture needs a real collision")
    return p, log


class AxisTests(TestCase):
    def test_hidden_column(self):
        p,log = problem([[0]*10+[2]], [0]*10+[3])
        stats = {}
        result = repair(p.loop,log,Budget(2500),stats,verify.AXIS_FLOW)
        self.assertEqual(stats["axes"], [12])
        self.assertEqual(stats["thresholds"], [])
        self.assertEqual(stats["restarts"], 0)
        p.check_invariant(result[1])
        self.assertIn("x12",result[1])

    def test_gap_between_constants(self):
        p,log = problem([[x] for x in range(1,11)]+[[40]], [41])
        stats = {}
        result = repair(p.loop, log, Budget(2500), stats, verify.AXIS_FLOW)
        self.assertIn(40,stats["thresholds"])
        self.assertNotIn(40,log["cuts"])
        self.assertGreater(stats["new_limits"],0)
        p.check_invariant(result[1])

    def test_affine_separation_and_local_replay(self):
        p,log = problem([[2,0],[0,2]], [1,0])
        stats = {}
        result = repair(p.loop, log, Budget(2500), stats, verify.AFFINE_FLOW)
        self.assertIn((((2,1),(3,1)),2),stats["directions"])
        self.assertEqual(stats["restarts"],0)
        p.check_invariant(result[1])
        deps = analyze(p,result[1])
        self.assertGreater(deps["directions"],0)
        self.assertNotEqual(deps["removed_all"],"valid")

    def test_drop_only_non_difference_atoms(self):
        p,_ = problem([[0,2],[2,0]],[1,0])
        r = analyze(p,"x2+x3 == 2 and x2-x3 <= 2 and x3-x2 <= 2")
        self.assertEqual(r["directions"],1)
        self.assertEqual(r["single_drop_failures"],"1*x2+1*x3")
        self.assertNotEqual(r["removed_all"],"valid")

    def test_signed_feature_order_and_resets(self):
        p,_ = problem([[2,0],[0,2]], [1,0])
        old = DeltaPartitioned(p.loop,(0,1),{}, {})
        old.capacity = 100
        form = ((2,2),(3,-1))
        bank = LinearRegions(old,[(form,7)],{})
        for x,y in product(range(-2,3),repeat=2):
            point = (0,0,x,y)
            raw = value(form,point)
            self.assertEqual(bank.vector(point)[-2:],
                             tuple(bisect_left(bank.cuts,k) for k in (raw,-raw)))
            self.assertTrue(bank.admit(point))
            self.assertTrue(bank.includes(point))
            bank.reset()
            self.assertFalse(bank.includes(point))

    def test_bounded_template_language(self):
        kinds = list(templates(range(5)))
        self.assertEqual({len(f) for f in kinds},{2,3,4})
        self.assertEqual(len(kinds),len(set(kinds)))
        self.assertTrue(all(f[0][1]>0 and all(0<abs(c)<=3 for _,c in f) for f in kinds))
        p,_ = problem([[0,2],[2,0]],[1,0])
        bank = DeltaPartitioned(p.loop,(0,1),{}, {})
        self.assertEqual(fit(bank,[],Budget(500)),[])
