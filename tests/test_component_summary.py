from types import SimpleNamespace
from unittest import TestCase

import z3

from evaluation.chc_subset import targets
from loopinv import locations, component_summary as sc, verify
from loopinv.chc import parse_chc
from loopinv.ice import Budget, SearchStopped


CHAIN = """
(declare-fun A (Int Int Int) Bool)
(declare-fun B (Int Int Int) Bool)
(assert (forall ((n Int)) (=> (> n 0) (A 0 0 n))))
(assert (forall ((a Int)(i Int)(n Int))
  (=> (and (A a i n) (< i n)) (A (+ a 1) (+ i 1) n))))
(assert (forall ((a Int)(i Int)(n Int))
  (=> (and (A a i n) (>= i n)) (B a 0 n))))
(assert (forall ((a Int)(i Int)(n Int))
  (=> (and (B a i n) (< i n)) (B (- a 1) (+ i 1) n))))
(assert (forall ((a Int)(i Int)(n Int))
  (=> (and (B a i n) (>= i n) (not (= a 0))) false)))
"""


class ComponentTests(TestCase):
    def test_components(self):
        graph = SimpleNamespace(live={0:1,1:1,2:1,3:1},
                                edges=[(None,3),(3,1),(1,2),(2,1),(2,0),(0,None)])
        self.assertEqual(list(sc.components(graph)),[{3},{1,2},{0}])

    def test_forward_chain(self):
        p = parse_chc(CHAIN)
        graph = locations.Graph(p.loop)
        stats = {}
        inv = sc.learn(graph,Budget(3000),stats)
        self.assertIsNotNone(inv)
        self.assertEqual(stats["components"],2)
        p.check_invariant(graph.certificate(inv,Budget(3000),relation_model=True))

    def test_unsafe_does_not_verify(self):
        p = parse_chc(CHAIN.replace("(= a 0)","(= a 1)"))
        self.assertIsNone(sc.learn(locations.Graph(p.loop),Budget(3000),{}))
        answer = verify.solve(p.loop,verify.COMPONENTS,timeout_ms=3000)
        self.assertEqual(answer["status"],"VIOLATED")
        p.check_trace(answer["trace"])

    def test_affine_and_stride(self):
        x,y = z3.Ints("x y")
        bank = sc.Summary((x,y),[-1,0,1])
        for pt in [(0,1),(2,5),(6,13)]:
            bank.join(pt)
        s = z3.Solver()
        s.add(bank.formula,z3.Or(y!=2*x+1,x%2!=0))
        self.assertEqual(s.check(),z3.unsat)
        bank.join((3,7))
        s = z3.Solver()
        s.add(bank.formula,x==3)
        self.assertEqual(s.check(),z3.sat)

    def test_deadline_and_subset(self):
        p = parse_chc(CHAIN)
        with self.assertRaises(SearchStopped):
            sc.learn(locations.Graph(p.loop),Budget(0),{})
        self.assertEqual(len(targets("multi")),201)
        self.assertEqual(len(targets("gap")),25)
        self.assertLess(targets("gap"),targets("multi"))
        with self.assertRaises(ValueError):
            targets("test")
