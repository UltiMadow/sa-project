"""Regression tests for the hybrid pool and early bounded refutation."""

from unittest import TestCase
from unittest.mock import patch

from loopinv.chc import parse_chc
from loopinv.ice import Budget, SearchStopped
from loopinv.layers import EAGER_LIMIT, pool_size
from loopinv.scheduling import EARLY_BOUND, EARLY_CAP_MS, Interleaver
from loopinv.stages import LinearBudget
from loopinv.synthesis import Result, fixed_predicates
from loopinv.verify import GUIDES, _live_search, solve


def counter(bad):
    return parse_chc(f"""
        (declare-fun R (Int) Bool)
        (assert (R 0))
        (assert (forall ((x Int)) (=> (R x) (R (+ x 1)))))
        (assert (=> (R {bad}) false))""")


def sample(width):
    types = " ".join(["Int"]*width)
    zeros = " ".join(["0"]*width)
    ones = " ".join(["1"]*width)
    return parse_chc(f"""
        (declare-fun R ({types}) Bool)
        (assert (R {zeros}))
        (assert (=> (R {ones}) false))""")


class PoolTests(TestCase):
    def test_formula_and_routing(self):
        for width, policy in ((3, "eager"), (15, "layered")):
            p = sample(width)
            size = pool_size(p.loop)
            self.assertEqual(size, len(fixed_predicates(p.loop, Budget(1000))))
            self.assertEqual(size <= EAGER_LIMIT, policy == "eager")
            r = solve(p.loop, "hybrid-pool")
            self.assertEqual(r["pool_policy"], policy)
            self.assertEqual(r["property_hit"], "Q")
            self.assertEqual(r["initial_fixed"], 0)
            p.check_invariant(r["invariant"])

    def test_materialized_pool_is_selected_without_naming_a_program(self):
        p = counter(1)
        self.assertEqual(solve(p.loop, "hybrid-pool")["initial_fixed"], pool_size(p.loop))
        with patch("loopinv.verify.EAGER_LIMIT", 0):
            r = solve(p.loop, "hybrid-pool")
            self.assertEqual(r["initial_fixed"], 1+2*len(p.loop.constants))
            p.check_trace(r["trace"])

    @staticmethod
    def attempt(ms, rounds=5):
        return Result(status="UNKNOWN", reason="test", invariant=None, checks={},
                      candidate_counts={"fixed": 10}, rounds=rounds,
                      queries={"selection": 7}, elapsed_ms=ms)

    def test_retry_preserves_initial_guard_basis_for_extension(self):
        loop = sample(3).loop
        policy = Interleaver(Budget(10000), 10000, None, elastic=False)
        first = self.attempt(1200)
        first.guard_basis = (tuple(fixed_predicates(loop, Budget(1000))), ())
        with patch("loopinv.verify.synthesize", side_effect=[first, self.attempt(100)]) as call:
            result, retried = _live_search(loop, "arithmetic-or", 10000, policy, GUIDES)
        self.assertTrue(retried)
        self.assertTrue(call.call_args_list[0].kwargs["guarded_linear"])
        self.assertFalse(call.call_args_list[1].kwargs["guarded_linear"])
        self.assertIs(result.guard_basis, first.guard_basis)

    def test_retry_shares_time_rounds_and_counts(self):
        policy = Interleaver(Budget(10000), 10000, None, elastic=False)
        with patch("loopinv.verify.synthesize", side_effect=[self.attempt(1400), self.attempt(300)]) as call:
            result, retried = _live_search(sample(3).loop, "hybrid-pool", 10000, policy, GUIDES)
        self.assertTrue(retried)
        self.assertEqual(result.rounds, 10)
        self.assertEqual(result.queries["selection"], 14)
        self.assertEqual(result.elapsed_ms, 1700)
        self.assertFalse(call.call_args_list[0].kwargs["layered"])
        opts = call.call_args_list[1].kwargs
        self.assertTrue(opts["layered"])
        self.assertEqual((opts["max_rounds"], opts["timeout_ms"], opts["property_candidates"]), (123, 600, "off"))

    def test_only_completed_prefix_can_grant_extra_time(self):
        for complete, rounds, retry in ((False, 5, False), (True, 5, True), (True, 128, False)):
            policy = Interleaver(Budget(10000), 10000, None, elastic=False)
            policy.early_event = dict(completed=complete, extra_ice_ms=0)
            with patch("loopinv.verify.synthesize", side_effect=[self.attempt(2001, rounds),
                                                               self.attempt(100)]) as call:
                _, ran = _live_search(sample(3).loop, "probe-first", 10000, policy, GUIDES)
                self.assertEqual(ran, retry)
                self.assertEqual(call.call_count, 1+int(retry))
                self.assertEqual(policy.early_event["extra_ice_ms"], 2000 if retry else 0)


class EarlyProbeTests(TestCase):
    def test_successful_property_precedes_early_probe(self):
        p = sample(2)
        with patch("loopinv.scheduling.Unrolling", side_effect=AssertionError):
            r = solve(p.loop, "probe-first")
        self.assertEqual((r["status"], r["events"], r["initial_fixed"]), ("PROVED", [], 0))
        p.check_invariant(r["invariant"])

    def test_bounded_trace_depth_and_accounting(self):
        for depth in (0, 1, 3, EARLY_BOUND):
            p = counter(depth)
            r = solve(p.loop, "probe-first")
            self.assertEqual((r["phase"], r["status"], r["depth"]), ("early-bmc", "VIOLATED", depth))
            self.assertEqual((r["initial_fixed"], r["added_pairs"]), (0, 0))
            self.assertEqual(r["queries"], r["ice_queries"]+r["probe_queries"]+r["search_queries"])
            self.assertEqual(r["probe_queries"], depth+1)
            p.check_trace(r["trace"])

    def test_depth_bound_and_repeated_probe(self):
        p = counter(3)
        policy = Interleaver(Budget(10000), 10000, 2)
        policy.enable_early(10000)
        self.assertEqual(policy.early_ms, EARLY_CAP_MS)
        budget = LinearBudget(2000, (1000,))
        self.assertIsNone(policy.before_pool(p.loop, budget))
        self.assertEqual(policy.early_event["bound"], 2)
        self.assertFalse(policy.early_event["completed"])
        self.assertEqual(policy.early_event["queries"], 3)
        self.assertIsNone(policy.before_pool(p.loop, budget))
        self.assertEqual(policy.events, [])
        self.assertEqual(solve(p.loop, "probe-first", max_depth=2)["status"], "UNKNOWN")

    def test_deeper_error_continues_to_completion(self):
        p = counter(EARLY_BOUND+1)
        r = solve(p.loop, "probe-first")
        self.assertTrue(r["events"][0]["completed"])
        self.assertEqual(r["status"], "VIOLATED")
        self.assertNotEqual(r["phase"], "early-bmc")
        p.check_trace(r["trace"])

    def test_timeout_or_invalid_witness_has_no_decision(self):
        for failure in (SearchStopped("timeout"), ValueError("bad witness")):
            policy = Interleaver(Budget(10000), 10000, None)
            policy.enable_early(10000)
            with patch("loopinv.scheduling.certify", side_effect=failure):
                self.assertIsNone(policy.before_pool(counter(1).loop, LinearBudget(2000, (1000,))))
            self.assertEqual(policy.early_event["via"], "none")
            self.assertFalse(policy.early_event["completed"])
            self.assertIsNone(policy.winner)
