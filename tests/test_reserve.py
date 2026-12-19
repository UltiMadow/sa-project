"""Boundary cases for keeping C's fallback while extending active refinements."""

from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock, patch

from loopinv import contexts, locations, scheduling, verify
from loopinv.chc import parse_chc
from loopinv.ice import Budget, SearchStopped
from loopinv.reserve import ReservedRefinement as Plan


def budget(deadline):
    return SimpleNamespace(deadline=deadline)


class ReservationTests(TestCase):
    def setUp(self):
        self.clock = self.enterContext(patch("loopinv.reserve.monotonic", return_value=0.))
        self.stats = {}
        self.child = budget(1.)

    def record(self, plan, points, *, cap=8):
        for i,point in enumerate(points,1):
            self.clock.return_value = .1*i
            ok = plan.record(point, i, cap)
            if not ok:
                return i
        return None

    def test_rounds_and_wall_grants_are_independent(self):
        plan = Plan.location(self.child,budget(4.),self.stats,False)
        self.assertIsNone(self.record(plan,range(8),cap=192))
        self.assertEqual(self.child.deadline,1.)
        self.assertFalse(self.stats)
        self.clock.return_value = 0.
        self.child.deadline = 10.
        plan = Plan.location(self.child,budget(12.),self.stats,False)
        self.assertEqual(self.record(plan,range(18)),16)
        self.assertEqual(self.stats["extra_rounds"],8)
        self.assertNotIn("grant_ms",self.stats)

    def test_repeat_window_cannot_borrow(self):
        plan = Plan(self.child,4.,self.stats)
        self.assertEqual(self.record(plan,[1,2,3,4,5,1,2,3]),8)
        self.assertEqual(self.child.deadline,1.)
        self.assertFalse(self.stats)

    def test_six_distinct_witnesses_and_tail_reserve(self):
        plan = Plan.location(self.child,budget(2.95),self.stats,True)
        self.assertIsNone(self.record(plan,[1,2,3,4,5,6,1,2]))
        self.assertAlmostEqual(self.child.deadline,1.45)
        self.assertAlmostEqual(self.stats["grant_ms"],450.)
        self.assertEqual(self.stats["extra_rounds"],1)

    def test_single_slow_round_does_not_set_the_loan(self):
        plan = Plan(self.child,4.,self.stats)
        for i in range(1,9):
            self.clock.return_value = .85 + i*.005
            plan.record(i,i,192)
        self.assertAlmostEqual(self.child.deadline,1.29)

    def test_protect_only_actual_overrun(self):
        parent = budget(5.)
        plan = Plan.context(self.child,parent,self.stats)
        self.record(plan,range(8))
        self.assertAlmostEqual(self.child.deadline,1.7)
        self.clock.return_value = 1.2
        plan.protect_fallback(parent,budget(8.))
        self.assertAlmostEqual(parent.deadline,5.2)
        self.assertEqual(self.stats["fallback_ms"],200.)

    def test_protect_both_fallback_and_tail(self):
        parent = budget(2.4)
        plan = Plan.context(self.child,parent,self.stats)
        self.record(plan,range(8))
        self.assertAlmostEqual(self.child.deadline,1.4)
        self.clock.return_value = 1.2
        plan.protect_fallback(parent,budget(4.))
        self.assertAlmostEqual(parent.deadline,2.5)

    def test_expired_budget_stays_expired(self):
        parent = budget(2.)
        plan = Plan.context(self.child,parent,self.stats)
        self.clock.return_value = 1.
        self.assertFalse(plan.record(0,1,192))
        plan.checking()
        self.assertEqual(self.child.deadline,1.)
        self.clock.return_value = 2.1
        plan.protect_fallback(parent,budget(5.))
        self.assertEqual(parent.deadline,2.)

    def test_candidate_can_finish_check_within_ceiling(self):
        plan = Plan(self.child,1.2,self.stats)
        self.clock.return_value = .92
        plan.checking()
        self.assertAlmostEqual(self.child.deadline,1.2)
        self.assertEqual(self.stats["grant_ms"],200.)

    def test_no_context_time_taken_when_trial_completes_early(self):
        parent = budget(4.)
        plan = Plan.context(self.child,parent,self.stats)
        self.clock.return_value = .95
        plan.checking()
        plan.protect_fallback(parent,budget(6.))
        self.assertEqual(parent.deadline,4.)
        self.assertNotIn("fallback_ms",self.stats)


class IntegrationTests(TestCase):
    def test_single_relation_can_use_spare_rounds(self):
        clock = Budget(3000)
        obj = SimpleNamespace(graph=None, teacher=None, select=lambda _: {}, refine=lambda *args: None)
        stats = dict(mask_rounds=0,mask_samples=0)
        plan = Plan.location(clock,Budget(5000),stats,False)
        deadline = clock.deadline
        with patch.object(locations,"violation",side_effect=[(i,i+1) for i in range(200)]+[None]):
            result = locations.LocationMasks.learn(obj,clock,stats,elastic=True,progress=plan)
        self.assertEqual(result,{})
        self.assertEqual(stats["extra_rounds"],9)
        self.assertEqual(clock.deadline,deadline)

    def test_timeout_in_context_search_is_inconclusive(self):
        program = parse_chc("""
            (declare-fun R (Bool Bool Int) Bool)
            (assert (R true true 1))
            (assert (=> (R false false 0) false))""")
        stats = {}
        with patch.object(contexts,"refine",side_effect=SearchStopped("timeout")):
            result = contexts.attempt(program.loop,(),Budget(3000),stats,protected_wall=Budget(4000))
        self.assertIsNone(result)
        self.assertEqual(stats["stop"],"timeout")

    def test_replay_extension_only_for_concrete_witness(self):
        wall = budget(10.)
        for protected in (False,True):
            engine = scheduling.Interleaver(wall,10000,16)
            engine.enable_early(10000)
            engine.reserve_replay = protected
            sub = SimpleNamespace(deadline=.5,queries={},started=0.)
            with patch.object(scheduling,"Budget",return_value=sub), \
                    patch.object(scheduling,"monotonic",side_effect=[0.,.47,.56,.56]), \
                    patch.object(scheduling,"isolated_loop"), \
                    patch.object(scheduling,"Unrolling") as make, \
                    patch.object(scheduling,"certify",return_value={"depth":1}):
                make.return_value.search.return_value = [(0,),(1,)]
                trace = engine.before_pool(None,Mock())
            self.assertEqual(trace is not None,protected)
            self.assertAlmostEqual(sub.deadline,.67 if protected else .5)
            make.return_value.search.assert_called_once_with(16,sub)
            self.assertEqual(wall.deadline,10.)

    def test_unsafe_input_retains_certified_trace(self):
        program = parse_chc("""
            (declare-fun R (Bool Bool Int) Bool)
            (assert (R false false 0))
            (assert (forall ((x Int)) (=> (R false false x) (R true true (+ x 1)))))
            (assert (=> (R true true 1) false))""")
        result = verify.solve(program.loop,"reserved-or",timeout_ms=3000)
        self.assertEqual(result["status"],"VIOLATED")
        program.check_trace(result["trace"])
