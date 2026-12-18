"""A completed prefix can earn time, never a safety verdict."""

from pathlib import Path
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock, patch

import z3

from loopinv import headroom, verify
from loopinv.bmc import Unrolling
from loopinv.chc import parse_chc
from loopinv.ice import Budget, SearchStopped
from loopinv.relational import relational_loop
from loopinv.relation_model import PREFIX

UNSAFE = """
(declare-fun R (Bool Bool Int) Bool)
(assert (R false false 0))
(assert (forall ((x Int)) (=> (R false false x) (R true true (+ x 1)))))
(assert (=> (R true true 1) false))
"""


def deadline(value):
    return SimpleNamespace(deadline=value)


class PrefixTests(TestCase):
    def test_proof_reserve_requires_a_complete_prefix(self):
        for event in (None, {"completed":False, "elapsed_ms":20}):
            self.assertEqual(headroom.proof_end(2,10,6,event),6)

    def test_bounded_transfer_scales_with_cost(self):
        def end(elapsed,original):
            return headroom.proof_end(2,10,original,dict(completed=True,elapsed_ms=elapsed))
        self.assertEqual(end(20,6),7.5)
        self.assertAlmostEqual(end(20,8),9.15)
        self.assertAlmostEqual(end(900,8),8.5)
        self.assertAlmostEqual(end(900,9),9)
        self.assertEqual(headroom.proof_end(9,10,9.7,dict(completed=True,elapsed_ms=50)),9.7)

    def test_prefix_uses_one_incremental_solver(self):
        child,wall = deadline(.5),deadline(10)
        search = Mock(last_unsat=-1)
        search.probe.side_effect = [None,None,None,[(0,),(1,),(2,),(3,)]]
        with patch.object(headroom,"monotonic",side_effect=[.03,.10,.2]):
            points = headroom.early_search(search,16,child,wall,0)
        self.assertEqual(len(points),4)
        self.assertEqual(search.last_unsat,2)
        self.assertEqual(search.extend.call_count,3)
        self.assertEqual(child.deadline,.9)
        self.assertEqual(wall.deadline,10)

    def test_no_new_time_for_expired_or_short_prefix(self):
        for bound,now in ((1,.4),(2,.5),(2,.6)):
            child = deadline(.5)
            search = Mock()
            search.probe.return_value = None
            with patch.object(headroom,"monotonic",return_value=now):
                self.assertIsNone(headroom.early_search(search,bound,child,deadline(10),0))
            self.assertEqual(child.deadline,.5)

    def test_borrow_at_most_one_eighth_of_remaining_time(self):
        child = deadline(.3)
        search = Mock()
        search.probe.side_effect = [None,None,None,SearchStopped("timeout")]
        with patch.object(headroom,"monotonic",return_value=.16), self.assertRaises(SearchStopped):
            headroom.early_search(search,16,child,deadline(4),0)
        self.assertEqual(child.deadline,.5)
        self.assertEqual(search.last_unsat,2)

    def test_real_bmc_respects_depth_and_checks_evidence(self):
        program = parse_chc(UNSAFE)
        wall = Budget(5000)
        for depth in (0,1):
            plain = Unrolling(program.loop).search(depth,Budget(1000))
            other = headroom.early_search(Unrolling(program.loop),depth,Budget(1000),wall,wall.started)
            self.assertEqual(plain,other)
        result = verify.solve(program.loop,"prefix-budget",timeout_ms=3000)
        self.assertEqual(result["status"],"VIOLATED")
        program.check_trace(result["trace"])

    def test_exhausted_prefix_does_not_hide_deeper_counterexample(self):
        program = parse_chc("""
            (declare-fun P (Int) Bool)
            (assert (P 0))
            (assert (forall ((x Int)) (=> (P x) (P (+ x 1)))))
            (assert (=> (P 17) false))
        """)
        wall = Budget(3000)
        search = Unrolling(program.loop)
        self.assertIsNone(headroom.early_search(search,16,Budget(1000),wall,wall.started))
        self.assertEqual(search.last_unsat,16)
        search.extend()
        trace = search.probe(wall)
        self.assertEqual(trace,[(i,) for i in range(18)])

    def test_relation_certificate_kept(self):
        raw = (Path(__file__).resolve().parents[1]/"examples/relation_flag.smt2").read_text()
        program = parse_chc(raw)
        result = verify.solve(program.loop,"prefix-budget",timeout_ms=5000)
        self.assertEqual(result["status"],"PROVED")
        self.assertTrue(result["invariant"].startswith(PREFIX))
        program.check_invariant(result["invariant"])


class FusedValidationTests(TestCase):
    def test_repeated_step_conjuncts_keep_branch_and_constant_information(self):
        x,y = z3.Ints("x y")
        g = x < 17
        loop = relational_loop((x,),(y,),x==0,[z3.And(g,y==x+3),z3.And(g,y==x+5)],x>30)
        self.assertEqual(loop.transition.num_args(),2)
        for n in (17,3,5):
            self.assertTrue({n,-n} <= set(loop.constants))
        self.assertEqual(loop.deltas,((3,),(5,)))

    def test_reject_foreign_variables_and_nested_quantifiers(self):
        x,y,z = z3.Ints("x y z")
        for bad in (z==x,z3.And(x>1,z3.Exists(z,y==z)),z3.ForAll(z,x>z)):
            with self.subTest(step=str(bad)), self.assertRaises(ValueError):
                relational_loop((x,),(y,),x==0,[bad],x>1,allow_existential_steps=True)

    def test_local_projection_and_repeated_parameter(self):
        program = parse_chc("""
            (declare-fun R (Int Int) Bool)
            (assert (R 0 0))
            (assert (forall ((x Int) (y Int) (k Int))
                (=> (and (R x x) (= y (+ x k)) (= k 1)) (R y y))))
            (assert (forall ((x Int) (y Int)) (=> (and (R x y) (distinct x y)) false)))
        """)
        program.check_invariant("x0 == x1")
        self.assertEqual(set(program.checks.values()),{"unsat"})
