"""Exact translation images, failures and fallback."""
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

import z3

from evaluation.chc_evolve import select
from loopinv import locations, translation_closure as trans, verify
from loopinv.chc import parse_chc
from loopinv.ice import Budget,SearchStopped
from tests.test_component_summary import CHAIN


class TranslationTests(TestCase):
    def setUp(self):
        self.x,self.y = z3.Ints("x y")
        self.g = SimpleNamespace(x=(self.x,),y=(self.y,))

    def equivalent(self,left,right):
        s = z3.Solver()
        s.add(left!=right)
        self.assertEqual(s.check(),z3.unsat)

    def test_interior_break(self):
        x,y = self.x,self.y
        step = z3.And(y==x+1,x!=4)
        self.equivalent(trans.closure(self.g,x==0,step,(1,),Budget(2000)),z3.And(0<=x,x<=4))

    def test_negative_stride(self):
        x,y = self.x,self.y
        inv = trans.closure(self.g,x==7,z3.And(y==x-2,x>=0),(-2,),Budget(2000))
        self.equivalent(inv,z3.And(x<=7,x>=-1,x%2==1))

    def test_zero_and_disabled_steps(self):
        x,y = self.x,self.y
        for step in (y==x,z3.BoolVal(False)):
            move = trans.displacement(self.g,step,Budget(1000))
            self.equivalent(trans.closure(self.g,x==8,step,move,Budget(1000)),x==8)

    def test_reject_alternative_moves(self):
        with self.assertRaisesRegex(SearchStopped,"nonuniform"):
            trans.displacement(self.g,z3.Or(self.y==self.x+1,self.y==self.x+2),Budget(1000))

    def test_replay_and_unsafe(self):
        p = parse_chc(CHAIN)
        stats = dict(queries=0)
        pair = trans.attempt(p.loop,Budget(3000),stats)
        self.assertEqual(stats["translations"],2)
        p.check_invariant(pair[1])
        q = parse_chc(CHAIN.replace("(= a 0)","(= a 1)"))
        self.assertIsNone(trans.attempt(q.loop,Budget(3000),dict(queries=0)))
        r = verify.solve(q.loop,verify.TRANSLATION,timeout_ms=3000)
        self.assertEqual(r["status"],"VIOLATED")
        q.check_trace(r["trace"])

    def test_certificate_failure_and_deadline(self):
        p = parse_chc(CHAIN)
        with patch.object(locations.Graph,"certificate",side_effect=ValueError("reject")):
            self.assertIsNone(trans.attempt(p.loop,Budget(3000),dict(queries=0)))
        self.assertIsNone(trans.attempt(p.loop,Budget(0),dict(queries=0)))

    def test_cyclic_dependencies(self):
        graph = SimpleNamespace(live={0:1,1:1},edges={(0,1):True,(1,0):True},x=(self.x,))
        with self.assertRaisesRegex(SearchStopped,"cycle"):
            trans.propagate(graph,Budget(500),{})

    def test_previous_profile_skips_closure(self):
        p = parse_chc(CHAIN)
        with patch.object(trans,"attempt",side_effect=AssertionError):
            locations.attempt(p.loop,True,Budget(1000),balanced=True,relation_model=True)

    def test_development_only(self):
        data = {"one":{"shape":"multi"},"two":{"shape":"mixed"}}
        self.assertEqual(select(data,set(),"multi"),["one"])
        with self.assertRaises(ValueError):
            select(data,set(),"holdout")
