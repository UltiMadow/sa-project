"""Progress-gated BMC, ICE handoff and matched development samples."""
from time import monotonic
from unittest import TestCase
from unittest.mock import Mock,patch

from evaluation import paced_trials as trials
from loopinv import steady,verify
from loopinv.bmc import Unrolling
from loopinv.ice import Budget,SearchStopped
from tests.test_scheduling import counter
from tests.test_context_trials import outcome


class PacingTests(TestCase):
    def test_short_limit_never_advances_past_bound(self):
        search = Unrolling(counter(6))
        budget = Budget(300)
        ceiling = budget.deadline
        stats = {}
        self.assertIsNone(steady.prefix(search,4,budget,budget.started,stats))
        self.assertEqual(search.last_unsat,4)
        self.assertNotIn("prefix_checkpoint_ms",stats)
        self.assertEqual(ceiling,budget.deadline)

    def test_early_hit_stops_without_continuation(self):
        search = Unrolling(counter(3))
        stats = {}
        self.assertEqual(steady.prefix(search,16,Budget(1100),monotonic(),stats),
                         [(0,),(1,),(2,),(3,)])
        self.assertNotIn("prefix_checkpoint_ms",stats)

    def test_second_half_does_not_replay_prefix(self):
        budget = Budget(1100)
        search = Unrolling(counter(11))
        stats = {}
        path = steady.prefix(search,16,budget,budget.started,stats)
        self.assertEqual(len(path),12)
        self.assertEqual(budget.queries["verification"],12)
        self.assertEqual(search.last_unsat,10)
        self.assertLessEqual(stats["prefix_slice_ms"],1100)

    def test_cancelled_depth_is_not_skipped(self):
        search = Unrolling(counter(10))
        original = search.probe
        def cancel(budget,phase):
            if search.last_unsat==8:
                raise SearchStopped("interrupted")
            return original(budget,phase)
        with patch.object(search,"probe",side_effect=cancel), self.assertRaises(SearchStopped):
            steady.prefix(search,16,Budget(1100),monotonic(),{})
        self.assertEqual(search.last_unsat,8)
        self.assertEqual(search.search(10,Budget(500))[-1],(10,))

    def test_checkpoint_honours_both_clocks(self):
        for elapsed,cap,expected in [(.10,1100,500),(.30,1100,870),(.45,1100,1100),(.3,400,400)]:
            budget = Budget(cap)
            stats = {}
            with patch("loopinv.steady.monotonic",return_value=budget.started+elapsed):
                steady.prefix(Mock(search=Mock(return_value=None)),16,budget,budget.started,stats)
            self.assertEqual(stats["prefix_slice_ms"],expected)

    def test_expansion_required_before_guard_handoff(self):
        self.assertFalse(steady.yield_to_repair(250,47,2.))
        self.assertFalse(steady.yield_to_repair(127,48,.39))
        self.assertTrue(steady.yield_to_repair(128,48,.1))
        self.assertTrue(steady.yield_to_repair(50,50,.41))
        self.assertIn(verify.PACED_FLOW,verify.MIXED_PROFILES)

    def test_eight_slots_or_abort(self):
        with patch("os.sched_getaffinity",return_value=set(range(7))),self.assertRaises(ValueError):
            trials.require_slots()
        with patch("os.sched_getaffinity",return_value=set(range(16))):
            trials.require_slots()
        self.assertEqual(trials.SLOTS,8)

    def test_unanimous_cross_batch_loss_is_retested(self):
        old = {trials.MAIN:{h:outcome("PROVED") for h in "abcd"}}
        data = {m:{h:outcome("PROVED") for h in "abcd"} for m in trials.METHODS}
        for m in trials.METHODS:
            data[m]["b"] = outcome("TIMEOUT")
        data[trials.NEW]["c"] = outcome("TIMEOUT")
        self.assertEqual(trials.selection({"a"},data,old),list("abc"))

    def test_frozen_main(self):
        info,*_ = trials.rel.cohort()
        groups,ids,archive = trials.previous_batch(info)
        self.assertEqual((len(ids),len(groups["new-proof"])),(40,11))
        self.assertEqual(len(trials.report.solved(archive[trials.MAIN])),714)
