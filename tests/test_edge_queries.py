"""Exact edge queries, dynamic candidates, and original-rule validation."""

from random import Random
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

import z3

from loopinv import locations,verify
from loopinv.chc import parse_chc
from loopinv.edge_queries import EdgeQueries
from loopinv.ice import Budget,SearchStopped


class EdgeQueryTests(TestCase):
    def setUp(self):
        self.x,self.y = z3.Ints("x y")
        self.graph = SimpleNamespace(x=(self.x,),y=(self.y,),edges={(0,1):self.y==self.x+1})
        self.stats = {}
        self.teacher = EdgeQueries(self.graph,self.stats)
        self.budget = Budget(15000)

    def ask(self,inv,goals=True):
        return locations.violation(self.graph,inv,self.budget,teacher=self.teacher,goals=goals)

    def test_exact_hits_and_changes_to_either_endpoint(self):
        x = self.x
        self.assertIsNone(self.ask({0:x<=1,1:x<=2}))
        self.assertIsNone(self.ask({0:x<=1,1:x<=2,2:x==9}))
        self.assertEqual(self.stats["edge_hits"],1)
        self.assertEqual(self.budget.queries["verification"],1)
        self.assertEqual(self.ask({0:x<=2,1:x<=2}),((0,(2,)),(1,(3,))))
        self.assertEqual(self.ask({0:x<=1,1:x<=1}),((0,(1,)),(1,(2,))))
        self.assertEqual(self.stats["edge_reuses"],2)
        self.assertEqual(self.stats["edge_sat"],2)
        self.assertIsNone(self.ask({0:x<=1,1:x<=2}))
        self.assertEqual(self.stats["edge_hits"],2)

    def test_changed_transition_and_graph_isolation(self):
        inv = {0:self.x==0,1:self.x==1}
        self.assertIsNone(self.ask(inv))
        self.graph.edges[0,1] = self.y==self.x+2
        self.assertEqual(self.ask(inv),((0,(0,)),(1,(2,))))
        with self.assertRaises(ValueError):
            locations.violation(SimpleNamespace(**vars(self.graph)),inv,self.budget,teacher=self.teacher)

    def test_facts_goals_self_loops_and_unconditional_edge(self):
        x,y = self.x,self.y
        self.graph.edges = {(None,0):y==0,(0,0):y==x+1,(0,None):x==3}
        self.assertEqual(self.ask({0:x>0}),(None,(0,(0,))))
        self.assertEqual(self.ask({0:x<=2}),((0,(2,)),(0,(3,))))
        self.assertIsNone(self.ask({0:x>=0},goals=False))
        self.assertEqual(self.ask({0:x>=0}),((0,(3,)),None))
        self.graph.edges = {(None,None):z3.BoolVal(True)}
        self.assertEqual(self.ask({}),(None,None))

    def test_unsat_is_the_only_cacheable_answer(self):
        inv = {0:self.x==0,1:self.x==1}
        with patch.object(self.budget,"check",return_value=z3.unknown):
            with self.assertRaises(SearchStopped):
                self.ask(inv)
        self.assertFalse(self.teacher.valid)
        solver = self.teacher.solvers[0,1][1]
        self.assertEqual(solver.num_scopes(),0)
        with patch.object(self.budget,"check",side_effect=SearchStopped("timeout")):
            with self.assertRaises(SearchStopped):
                self.ask(inv)
        self.assertFalse(self.teacher.valid)
        self.assertEqual(solver.num_scopes(),0)
        self.assertIsNone(self.ask(inv))
        self.budget.deadline = 0
        with self.assertRaises(SearchStopped):
            self.ask(inv)

    def test_bound_on_resident_solvers_does_not_drop_an_edge(self):
        self.graph.edges[0,2] = self.y==self.x+2
        with patch("loopinv.edge_queries.MAX_SOLVERS",1):
            self.assertEqual(self.ask({i:self.x==min(i,1) for i in range(3)}),((0,(0,)),(2,(2,))))
        self.assertEqual(len(self.teacher.solvers),1)
        self.assertEqual(self.stats["edge_fresh"],1)

    def test_random_histories_match_first_failing_edge_and_witness_satisfies_it(self):
        rng = Random(985)
        x,y = self.x,self.y
        self.graph.edges = {(None,0):y==0,(0,1):z3.And(y>=x,y<=x+2),
                            (1,1):y==x-1,(1,None):x>=6}
        for _ in range(180):
            inv = {i:z3.And(x>=rng.randint(-4,1),x<=rng.randint(0,8)) for i in (0,1)}
            reference = locations.violation(self.graph,inv,self.budget)
            actual = self.ask(inv)
            def key(sample):
                return None if sample is None else tuple(p[0] if p else None for p in sample)
            self.assertEqual(key(reference),key(actual))
            if actual is not None:
                i,j = key(actual)
                a,b = actual
                solver = z3.Solver()
                solver.add(self.graph.edges[i,j])
                if a:
                    solver.add(x==a[1][0],inv[i])
                if b:
                    solver.add(y==b[1][0],z3.Not(z3.substitute(inv[j],(x,y))))
                self.assertEqual(solver.check(),z3.sat)

    def test_reduced_learning_uses_cache_but_final_check_is_fresh(self):
        program = parse_chc("""
            (declare-fun A (Int) Bool)
            (declare-fun B (Int) Bool)
            (assert (A 0))
            (assert (forall ((x Int)) (=> (A x) (B (+ x 2)))))
            (assert (forall ((x Int)) (=> (B x) (A (- x 2)))))
            (assert (=> (B 0) false))""")
        with patch.object(locations.Graph,"backward",return_value=None), \
                patch.object(locations,"violation",wraps=locations.violation) as check:
            proof,stats = locations.attempt(program.loop,True,self.budget,stable=True,local_or=True,
                                           protected=True,relation_model=True,extend=True,
                                           incremental=True,incremental_local=True,incremental_queries=True)
        self.assertGreater(stats["edge_checks"],0)
        self.assertEqual(stats["mask_samples"],stats["edge_sat"])
        self.assertIsNone(check.call_args.kwargs.get("teacher"))
        program.check_invariant(proof[1])

    def test_unsafe_trace_is_replayed(self):
        program = parse_chc("""
            (declare-fun R (Bool Bool Int) Bool)
            (assert (R false false 0))
            (assert (forall ((x Int)) (=> (R false false x) (R true true (+ x 1)))))
            (assert (=> (R true true 1) false))""")
        answer = verify.solve(program.loop,verify.INCREMENTAL_QUERIES,timeout_ms=3000)
        self.assertEqual(answer["status"],"VIOLATED")
        program.check_trace(answer["trace"])
