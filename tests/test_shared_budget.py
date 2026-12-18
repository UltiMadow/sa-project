"""Real clocks run the solver. Deterministic clocks exercise boundary conditions."""

from pathlib import Path
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock, patch

from loopinv import scheduling, verify
from loopinv.chc import parse_chc
from loopinv.ice import Budget, SearchStopped
from loopinv.relation_model import PREFIX
from loopinv.reserve import ReservedRefinement
from loopinv.shared_budget import SharedBudget, probe_prefix


def clock(end):
    return SimpleNamespace(started=0., deadline=end)


class PoolTests(TestCase):
    def test_limit_and_reuse_of_unused_time(self):
        pool = SharedBudget(clock(10))
        self.assertEqual(pool.reserve("bmc", .08), .08)
        self.assertAlmostEqual(pool.remaining, 2.42)
        pool.finish("bmc", .015)
        self.assertAlmostEqual(pool.remaining, 2.485)
        self.assertEqual(pool.reserve("retry", 2.), 2.)
        pool.finish("retry", 1.7)
        self.assertAlmostEqual(pool.reserve("location", 1.5), .785)
        pool.finish("location", 3)
        self.assertAlmostEqual(pool.remaining, 0)
        self.assertEqual(pool.report()["spent_ms"], {"bmc":15., "retry":1700., "location":785.})
        self.assertEqual(pool.wall.deadline, 10)

    def test_one_active_phase_and_no_reopening(self):
        pool = SharedBudget(clock(3))
        self.assertEqual(pool.limit, .75)
        self.assertEqual(pool.reserve("retry", 2), .75)
        with self.assertRaises(RuntimeError):
            pool.reserve("location", .2)
        pool.finish("retry", -.2)
        self.assertEqual(pool.remaining, .75)
        with self.assertRaises(RuntimeError):
            pool.reserve("retry", .2)

    def test_extensions_only_charge_increment_and_keep_tail(self):
        pool, child = SharedBudget(clock(10)), clock(7.)
        pool.extend("location", child, 7.8, 6.9)
        pool.extend("location", child, 7.5, 7.2)
        pool.extend("location", child, 10., 7.4)
        self.assertAlmostEqual(child.deadline, 8.5)
        self.assertAlmostEqual(pool.granted["location"], 1.5)
        pool.finish("location", 1.)
        self.assertAlmostEqual(pool.remaining, 1.5)

    def test_never_revive_a_clock(self):
        pool, child = SharedBudget(clock(9)), clock(3)
        pool.extend("location", child, 5., 3.)
        self.assertEqual(child.deadline, 3.)
        self.assertFalse(pool.granted)

    def test_expensive_incomplete_and_truncated_prefixes_do_not_fund_retry(self):
        pool = SharedBudget(clock(10))
        for event in (None, dict(completed=False,elapsed_ms=5),
                      dict(completed=True,elapsed_ms=350),dict(completed=True,elapsed_ms=502)):
            self.assertEqual(pool.retry_ms(1900,100,event,2.5,multiple=True), 0)
        self.assertEqual(pool.remaining, 2.5)

    def test_preserve_time_for_proof_and_completion(self):
        pool = SharedBudget(clock(10))
        event = dict(completed=True,elapsed_ms=75)
        self.assertEqual(pool.retry_ms(1800,250,event,3.,multiple=True),1250)
        pool.finish("retry", .25)
        self.assertEqual(pool.remaining, 2.25)

    def test_parent_compensation_is_not_a_second_loan(self):
        wall, parent, child = clock(10), clock(6), clock(2)
        pool = SharedBudget(wall)
        plan = ReservedRefinement.context(child,parent,{},pool)
        with patch("loopinv.reserve.monotonic",return_value=1.9):
            plan.checking()
        with patch("loopinv.reserve.monotonic",return_value=2.2):
            plan.protect_fallback(parent,wall)
            plan.finish()
        self.assertAlmostEqual(parent.deadline,6.2)
        self.assertAlmostEqual(pool.remaining,2.3)
        self.assertIsNone(pool.active)


class PrefixTests(TestCase):
    def simulate(self,times,bound=16):
        pool, child, search = SharedBudget(clock(10)), clock(.5), Mock()
        search.probe.return_value = None
        with patch("loopinv.shared_budget.monotonic", side_effect=times):
            self.assertIsNone(probe_prefix(search,bound,child,pool,0))
        self.assertEqual(search.probe.call_count,bound+1)
        self.assertEqual(search.last_unsat,bound)
        return pool, child

    def test_one_affordable_extension_near_the_end(self):
        times = [i*.03 for i in range(11)] + [.32,.35,.39,.43,.47,.51]
        pool, child = self.simulate(times)
        self.assertAlmostEqual(child.deadline,.528)
        self.assertAlmostEqual(pool.granted["bmc"],.028)

    def test_no_extension_when_slow_expired_fast_or_truncated(self):
        for times,bound in (([i*.05 for i in range(17)],16),
                            ([i*.01 for i in range(17)],16),
                            ([i*.03 for i in range(16)],15),
                            ([i*.02 for i in range(13)]+[.44,.49,.5,.51],16)):
            with self.subTest(bound=bound):
                pool,child = self.simulate(times,bound)
                self.assertEqual(child.deadline,.5)
                self.assertFalse(pool.granted)

    def test_timeout_cannot_trigger_a_retry(self):
        policy = scheduling.Interleaver(Budget(10000),10000,None)
        policy.enable_early(10000)
        policy.shared = SharedBudget(policy.wall)
        with patch.object(scheduling,"isolated_loop"), patch.object(scheduling,"Unrolling") as make:
            make.return_value.probe.side_effect = SearchStopped("timeout")
            self.assertIsNone(policy.before_pool(None,Mock()))
        self.assertFalse(policy.early_event["completed"])
        self.assertFalse(policy.shared.granted)

    def test_keeps_multi_relation_checker(self):
        path = Path(__file__).resolve().parents[1]/"examples/relation_flag.smt2"
        program = parse_chc(path.read_text())
        answer = verify.solve(program.loop,"shared-budget",timeout_ms=5000)
        self.assertEqual(answer["status"],"PROVED")
        self.assertTrue(answer["invariant"].startswith(PREFIX))
        program.check_invariant(answer["invariant"])
        report = answer["shared_budget"]
        self.assertAlmostEqual(report["limit_ms"],sum(report["spent_ms"].values())+
                               report["remaining_ms"],delta=.005)

    def test_retains_checked_error_and_respects_bound(self):
        program = parse_chc("""
        (declare-fun P (Int) Bool)
        (assert (P 0))
        (assert (forall ((x Int)) (=> (P x) (P (+ x 1)))))
        (assert (=> (P 3) false))
        """)
        answer = verify.solve(program.loop,"shared-budget",timeout_ms=3000)
        self.assertEqual(answer["status"],"VIOLATED")
        self.assertEqual(answer["trace"]["depth"],3)
        program.check_trace(answer["trace"])
        self.assertEqual(verify.solve(program.loop,"shared-budget",max_depth=2,
                                      timeout_ms=1200)["status"],"UNKNOWN")
