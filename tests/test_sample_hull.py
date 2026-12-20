from unittest import TestCase
from unittest.mock import patch

import z3

from loopinv import sample_hull as sh,verify
from loopinv.ice import Budget
from loopinv.chc import parse_chc
from loopinv.locations import Graph,sat_model

PRODUCT = """
(declare-fun A (Int Int Int Int) Bool)
(declare-fun B (Int Int Int Int Int) Bool)
(assert (forall ((a Int)(b Int)) (=> (and (>= a 0) (>= b 0)) (A a b a 0))))
(assert (forall ((a Int)(b Int)(i Int)(s Int))
  (=> (and (A a b i s) (> i 0)) (A a b (- i 1) (+ s b)))))
(assert (forall ((a Int)(b Int)(s Int)) (=> (A a b 0 s) (B a b s b 0))))
(assert (forall ((a Int)(b Int)(s Int)(j Int)(t Int))
  (=> (and (B a b s j t) (> j 0)) (B a b s (- j 1) (+ t a)))))
(assert (forall ((a Int)(b Int)(s Int)(t Int))
  (=> (and (B a b s 0 t) (not (= s t))) false)))
"""


class SampleHullTests(TestCase):
    def setUp(self):
        self.b = Budget(6000)
        self.p = parse_chc(PRODUCT)
        self.g = Graph(self.p.loop)

    def test_product_with_dependent_column(self):
        x,y,z,w = z3.Ints("u v w z")
        rows = [(i,j,i*j,3*i-2) for i in range(-2,3) for j in range(-2,3)]
        for cross in (True,False):
            c = sh.fit((x,y,z,w),rows,cross,self.b)
            self.assertIsNone(sat_model(z3.And(c,w!=3*x-2),self.b))
            self.assertEqual(sat_model(z3.And(c,z!=x*y),self.b) is None,cross)

    def test_guard_is_required(self):
        x,y = self.g.x[:2]
        points = {(i,max(0,i)**2,0,0,0) for i in range(-6,7)}
        goal = y==z3.If(x<0,0,x*x)
        for axes in ((),(0,)):
            c = sh.candidate(self.g,0,points,axes,True,self.b)
            self.assertEqual(sat_model(z3.And(c,z3.Not(goal)),self.b) is None,bool(axes))

    def test_original_certificate(self):
        stats = dict(queries=0)
        reason,text = sh.attempt(self.g,self.b,stats)
        self.assertEqual(reason,sh.REASON)
        self.assertGreater(stats["sample_points"],0)
        self.p.check_invariant(text)

    def test_unseen_bad_input_and_deadline(self):
        # Initial sampling uses a<=5. This error is reached for larger a.
        q = parse_chc(PRODUCT+'(assert (=> (A 20 2 20 0) false))')
        self.assertIsNone(sh.attempt(Graph(q.loop),self.b,dict(queries=0)))
        answer = verify.solve(q.loop,verify.SAMPLED,timeout_ms=3000)
        self.assertEqual(answer["status"],"VIOLATED")
        q.check_trace(answer["trace"])
        self.assertIsNone(sh.attempt(self.g,Budget(0),dict(queries=0)))

    def test_no_proof_on_certificate_rejection(self):
        with patch.object(self.g,"certificate",side_effect=ValueError("reject")):
            self.assertIsNone(sh.attempt(self.g,self.b,dict(queries=0)))
