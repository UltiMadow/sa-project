from types import SimpleNamespace as Obj
from unittest import TestCase
from unittest.mock import patch

import z3

from loopinv import steady, verify, contexts, disjunctions
from loopinv.ice import Budget, SearchStopped
from loopinv.locations import violation


class ScheduleTests(TestCase):
    def test_early_probe_only_grows_on_wide_projection(self):
        loop = Obj(bool_slots=range(9),state=range(40),relation_arities=(40,))
        self.assertEqual(steady.early_limit(loop,10000,500),1100)
        self.assertEqual(steady.early_limit(loop,800,50),100)
        loop.bool_slots = range(8)
        self.assertEqual(steady.early_limit(loop,10000,500),500)
        loop.bool_slots = range(9)
        loop.relation_arities = (40,40)
        self.assertEqual(steady.early_limit(loop,10000,500),500)

    def test_mixed_collision_and_small_landmarks(self):
        loop = Obj(bool_slots=(0,1),state=range(5),constants=(-1,0,1))
        self.assertTrue(steady.prefer_splits(loop,dict(thresholds=[2,5])))
        self.assertFalse(steady.prefer_splits(loop,dict(thresholds=[2],axes=[3])))
        self.assertFalse(steady.prefer_splits(loop,dict(thresholds=[99])))
        loop.constants = (0,100)
        self.assertFalse(steady.prefer_splits(loop,dict(thresholds=[2])))

    def test_projected_logging_is_deferred_only_for_steady(self):
        first = Obj(history=[],guard_basis=((),()))
        for mode,bits,on in [(verify.AFFINE_FLOW,9,True),(steady.PROFILE,9,False),(steady.PROFILE,8,True)]:
            loop = Obj(bool_slots=range(bits),state=range(12),relation_arities=(12,))
            with patch.object(contexts,"attempt",return_value=("proof","True")) as learn:
                disjunctions.attempt(loop,first,True,Budget(3000),mixed=mode,lazy=True,
                                     deferred=True,keep_conflict=True,multiguard=True)
                self.assertEqual(learn.call_args.kwargs["capture_final"],on)
                self.assertEqual(learn.call_args.kwargs["provenance"] is not None,on)

    def test_steps_supplement_sampled_forms(self):
        x,y = tuple(z3.Ints("a b c d")),tuple(z3.Ints("w x y z"))
        loop = Obj(state=x,next_state=y,transition=z3.Or(y[1]==x[1]+1,x[2]-y[2]==-2,y[3]==x[3]+2))
        bank = Obj(loop=loop,axes=[(i,None) for i in range(4)])
        forms = steady.moving_forms(bank,Budget(1000))
        self.assertIn(((1,2),(2,1),(3,-1)),forms)
        self.assertIn(((1,2),(3,-1)),forms)
        self.assertIn(((1,1),(2,1),(3,-1)),forms)
        self.assertEqual(len(forms),len(set(forms)))
        loop.transition = z3.And(y[1]==x[1]+1,y[2]==x[3]+1)
        self.assertEqual(steady.moving_forms(bank,Budget(1000)),[])

    def test_wide_graph_filter(self):
        self.assertTrue(steady.wide_graph(Obj(relation_arities=(12,)*16,bool_slots=())))
        self.assertFalse(steady.wide_graph(Obj(relation_arities=(12,)*16,bool_slots=(1,))))
        self.assertFalse(steady.wide_graph(Obj(relation_arities=(12,)*2,bool_slots=())))


class GoalZones(TestCase):
    def setUp(self):
        a,b,c,d = z3.Ints("a b c d")
        self.graph = Obj(x=(a,b),y=(c,d),live={0:1,1:2},
                         edges={(None,0):c==0,(0,1):z3.And(c==a,d==a),
                                (1,1):z3.And(c==a+1,d==b+1),(1,None):a>b})

    def test_original_edges_pass_with_mixed_arities(self):
        inv = steady.goal_zones(self.graph,Budget(1000),{})
        self.assertIsNotNone(inv)
        self.assertIsNone(violation(self.graph,inv,Budget(1000)))

    def test_unsafe_abstract_edge_is_no_answer(self):
        a,b = self.graph.x
        self.graph.edges[1,None] = a>=b
        self.assertIsNone(steady.goal_zones(self.graph,Budget(1000),{}))

    def test_expired_budget_does_not_prove(self):
        with self.assertRaises(SearchStopped):
            steady.goal_zones(self.graph,Budget(-1),{})
