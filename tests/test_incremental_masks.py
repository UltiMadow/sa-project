"""Prefix-by-prefix equivalence to the full location mask selector."""

from random import Random
from unittest import TestCase
from unittest.mock import patch

from loopinv import locations,verify
from loopinv.chc import parse_chc
from loopinv.guarded import repair,MAX_CLAUSES
from loopinv.ice import Budget,SearchStopped
from loopinv.incremental_masks import IncrementalSelector
from loopinv.masks import viable_mask


class IncrementalMaskTests(TestCase):
    def setUp(self):
        self.budget = Budget(10000)

    def reference(self,n,p,q,edges):
        live = viable_mask((1 << n)-1,p,q,edges,self.budget)
        return live, None if live is None else repair(live,q,edges,self.budget)

    def test_random_prefixes_reproduce_full_repair(self):
        rng = Random(9823)
        for n in (1,4,12,60,300):
            for _ in range(60):
                p,q,edges = [],[],[]
                search = IncrementalSelector(n)
                for _ in range(18):
                    for _ in range(rng.randint(1,3)):
                        k = rng.randrange(10)
                        x = rng.getrandbits(n)
                        if k==0:
                            p.append(x)
                        elif k<4:
                            q.append(x)
                        else:
                            edges.append((x,rng.getrandbits(n)))
                    live,want = self.reference(n,p,q,edges)
                    self.assertEqual(search.select(p,q,edges,self.budget),want)
                    if live is not None:
                        self.assertEqual(search.live,live)

    def test_multi_hop_implication_cascade_and_cycles(self):
        s = IncrementalSelector(5)
        edges = [(1,2),(2,4),(4,8),(8,1)]
        self.assertEqual(s.select([],[],edges,self.budget),0)
        self.assertEqual(s.select([1],[16],edges,self.budget),16)
        self.assertEqual(s.live,16)
        self.assertIsNone(s.select([1],[16,1],edges,self.budget))

    def test_old_edge_switches_witness_and_later_fires(self):
        s = IncrementalSelector(4)
        edges = [(3,4)]
        s.select([],[],edges,self.budget)
        s.select([2],[],edges,self.budget)
        self.assertEqual(s.live,13)
        edges.append((8,1))
        s.select([2,8],[],edges,self.budget)
        self.assertEqual(s.live,0)
        self.assertEqual(s.watch,{})

    def test_unchanged_prefix_skips_old_filters_and_new_negatives_take_priority(self):
        s = IncrementalSelector(6)
        edges = [(2,4),(1,2),(3,8)]
        q = [4]
        for neg in (None,None,8,16,32):
            if neg:
                q.append(neg)
            self.assertEqual(s.select([],q,edges,self.budget),self.reference(6,[],q,edges)[1])
        self.assertEqual(s.edge_visits,len(edges))
        self.assertGreater(s.reused,0)

    def test_new_edges_can_change_earlier_choices(self):
        s = IncrementalSelector(4)
        self.assertEqual(s.select([],[3],[],self.budget),1)
        self.assertEqual(s.select([],[3],[(4,1)],self.budget),2)
        self.assertEqual(s.select([2],[3],[(4,1)],self.budget),5)

    def test_zero_available_and_clause_cap(self):
        self.assertEqual(IncrementalSelector(0).select([],[],[],self.budget),0)
        n = MAX_CLAUSES+1
        q = [1<<k for k in range(n)]
        self.assertIsNone(IncrementalSelector(n).select([],q,[],self.budget))

    def test_budget_exhaustion_even_on_cached_prefix(self):
        s = IncrementalSelector(2)
        s.select([],[1],[],self.budget)
        self.budget.deadline = 0
        with self.assertRaises(SearchStopped):
            s.select([],[1],[],self.budget)

    def test_real_location_fit_and_original_rules(self):
        program = parse_chc("""
            (declare-fun A (Int) Bool)
            (declare-fun B (Int) Bool)
            (assert (A 0))
            (assert (forall ((x Int)) (=> (A x) (B (+ x 2)))))
            (assert (forall ((x Int)) (=> (B x) (A (- x 2)))))
            (assert (=> (B 0) false))""")
        with patch.object(locations.Graph,"backward",return_value=None):
            proof,stats = locations.attempt(program.loop,True,self.budget,protected=True,
                                           stable=True,local_or=True,relation_model=True,
                                           extend=True,incremental=True)
        self.assertIsNotNone(proof)
        self.assertIn("edge_visits",stats)
        program.check_invariant(proof[1])

    def test_error_is_still_replayed(self):
        program = parse_chc("""
            (declare-fun R (Bool Bool Int) Bool)
            (assert (R false false 0))
            (assert (forall ((x Int)) (=> (R false false x) (R true true (+ x 1)))))
            (assert (=> (R true true 1) false))""")
        result = verify.solve(program.loop,verify.INCREMENTAL_MASKS,timeout_ms=3000)
        self.assertEqual(result["status"],"VIOLATED")
        program.check_trace(result["trace"])
