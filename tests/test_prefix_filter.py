from types import SimpleNamespace
from unittest import TestCase

import z3

from loopinv.ice import Budget,SearchStopped
from loopinv.prefix_filter import PrefixFilter
from loopinv.separators import Bound,Clause,filter_reachable
from loopinv.bmc import Unrolling
from loopinv.chc import parse_chc
from tests.test_chc_paths import SAFE


class PrefixFilterTests(TestCase):
    def setUp(self):
        x,y = z3.Ints("counter next_counter")
        self.x = x
        self.loop = SimpleNamespace(state=(x,),next_state=(y,),names=("counter",),
                                    precondition=x==0,guard=x<2,transition=y==x+1,
                                    exit_condition=x>=2,postcondition=x<3)
        self.stats = {}
        self.cache = PrefixFilter(self.loop,self.stats)
        self.b = Budget(2000)

    def test_reverse_depth_and_dead_end(self):
        for k in (4,2,1,0,3,0):
            self.assertEqual(self.cache.probe(k,self.x>=0,self.b),(k,) if k<=2 else None)
        self.assertEqual(self.stats["extensions"],4)

    def test_scope_and_depth(self):
        clauses = [Clause((Bound(0,None,i),)) for i in range(3)]
        for d in (2,1,0,2,3):
            for guard in (self.x>=0,self.x==0,self.x>=1):
                expected = filter_reachable(self.loop,guard,clauses,d,self.b,{})
                self.assertEqual(self.cache.choose(guard,clauses,d,self.b,{}),expected)
        self.assertGreater(self.stats["reused_points"],0)
        self.assertGreater(self.stats["skipped_depths"],0)

    def test_against_independent_unrolling(self):
        loop = parse_chc(SAFE).loop
        cache = PrefixFilter(loop,{})
        for k in (3,1,2,0):
            s = Unrolling(loop)
            for _ in range(k):
                s.extend()
            for goal in (loop.state[0]==0,loop.state[-1]==7,loop.state[-1]>=0):
                self.assertEqual(cache.probe(k,goal,self.b) is None,s.probe(self.b,target=goal) is None)
        with self.assertRaises(ValueError):
            filter_reachable(self.loop,self.x>=0,[],1,self.b,{},cache=cache)

    def test_interrupted_probe(self):
        with self.assertRaises(SearchStopped):
            self.cache.probe(2,self.x==2,Budget(0))
        self.assertFalse(self.cache.through)
        self.assertEqual(self.cache.probe(2,self.x==2,self.b),(2,))
