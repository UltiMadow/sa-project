"""Ordered products are candidates. Arbitrary interleavings must be checked."""
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

import z3

from loopinv import translation_closure as tx,verify
from loopinv.ice import Budget,SearchStopped
from loopinv.chc import parse_chc


BRANCH = """
(declare-fun R (Int) Bool)
(declare-fun S (Int) Bool)
(assert (R 0))
(assert (forall ((x Int)) (=> (R x) (R (+ x 2)))))
(assert (forall ((x Int)) (=> (R x) (R (+ x 4)))))
(assert (forall ((x Int)) (=> (R x) (S x))))
(assert (=> (S 1) false))
"""


class MoveTests(TestCase):
    def setUp(self):
        self.x,self.y = z3.Ints("x y")
        self.g = SimpleNamespace(x=(self.x,),y=(self.y,))
        self.budget = Budget(3000)

    def test_exhaustive_or_ineligible(self):
        x,y = self.x,self.y
        step = z3.Or(y==x+1,y==x-2,y==x)
        self.assertEqual(tx.enumerate_moves(self.g,step,self.budget),[(-2,),(0,),(1,)])
        self.assertIsNone(tx.enumerate_moves(self.g,step,self.budget,2))
        self.assertIsNone(tx.enumerate_moves(self.g,y==x+x,self.budget))
        self.assertEqual(tx.enumerate_moves(self.g,z3.BoolVal(False),self.budget),[])

    def test_not_closed_under_interleaving(self):
        # First +2, then +1 reaches 3. The canonical +1* +2* misses 3.
        x,y = self.x,self.y
        step = z3.Or(z3.And(x==0,y==2),z3.And(x==2,y==3))
        g = SimpleNamespace(x=(x,),y=(y,),live={0:1},
                            edges={(None,0):y==0,(0,0):step,(0,None):x==3})
        with self.assertRaisesRegex(SearchStopped,"image rejected"):
            tx.propagate(g,self.budget,{},finite_moves=True)

    def test_reset(self):
        x,y = self.x,self.y
        inv = tx.tail(self.g,x==7,y==0,self.budget)
        self.assertIsNone(tx.sat_model(inv!=z3.Or(x==0,x==7),self.budget))
        with self.assertRaisesRegex(SearchStopped,"no constant tail"):
            tx.tail(self.g,x==7,y==x+1,self.budget)

    def test_certificate_and_unsafe_variant(self):
        p = parse_chc(BRANCH)
        stats = dict(queries=0)
        reason,text = tx.attempt(p.loop,self.budget,stats,finite_moves=True)
        p.check_invariant(text)
        self.assertIn("branch closure",reason)
        self.assertEqual(stats["branch_locations"],1)
        q = parse_chc(BRANCH.replace("(S 1)","(S 6)"))
        self.assertIsNone(tx.attempt(q.loop,self.budget,dict(queries=0),finite_moves=True))
        sol = verify.solve(q.loop,verify.FINITE_MOVES,timeout_ms=3000)
        self.assertEqual(sol["status"],"VIOLATED")
        q.check_trace(sol["trace"])

    def test_dont_build_ineligible_graph(self):
        with patch.object(tx,"Graph",side_effect=AssertionError):
            stats = dict(queries=0)
            tx.attempt(SimpleNamespace(relation_arities=(9,3)),self.budget,stats,finite_moves=True)
            self.assertEqual(stats["translation_stop"],"size")
            self.assertEqual(stats["queries"],0)
