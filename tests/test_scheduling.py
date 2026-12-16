import io
import json
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

from evaluation import scheduling_report
from loopinv import verify
from loopinv.acceleration import accelerated_bmc
from loopinv.challenge import verify_proof
from loopinv.history import Snapshot
from loopinv.ice import Budget, Counterexample
from loopinv.model import load_loop, parse_loop
from loopinv.scheduling import Interleaver, isolated_loop, proof_limit
from loopinv.stages import LinearBudget
from loopinv.synthesis import synthesize
from loopinv.trace import TraceFound, check_trace

EXAMPLE = Path(__file__).resolve().parents[1] / "examples" / "accelerated_phases.json"


def counter(n, post="False"):
    return parse_loop(dict(variables=["x"], pre="x == 0", guard=f"x < {n}",
                           branches=[dict(updates={"x": "x+1"})], post=post))


def edge(n):
    return Counterexample("preservation", (n,), (n+1,))


def history(size, target=10):
    return (Counterexample("initialization", (0,)), Counterexample("exit", (target,)),
            edge(0)) + tuple(edge(i) for i in range(100, 100+size-3))


class SchedulingTests(unittest.TestCase):
    def setUp(self):
        self.wall = Budget(10000)
        self.proof = LinearBudget(2000, (1000, 3000, 10000))
        self.policy = Interleaver(self.wall, 10000, None)

    def test_limits_and_deadline_are_distinct(self):
        self.assertEqual([proof_limit(t) for t in (1, 500, 10000)], [1, 125, 2000])
        self.assertEqual(Interleaver(self.wall, 500, None).slice_ms, 12)
        self.assertEqual(self.policy.slice_ms, 100)
        self.assertFalse(Interleaver(self.wall, 20, None).after_refine(counter(10), history(8), self.proof))
        with self.assertRaises(ValueError):
            synthesize(counter(10), interleave=self.policy)

    def test_probe_time_does_not_trip_linear_progress_gate(self):
        start = self.proof.started
        absolute = self.wall.deadline
        self.proof.begin(start)
        self.proof.feedback = 10
        self.proof.exclude_probe(0.2, absolute)
        with patch("loopinv.stages.monotonic", return_value=start+1.1):
            self.proof.before_selection()
            self.assertEqual(self.proof.decisions, [])
        self.assertAlmostEqual(self.proof.deadline-start, 2.2)
        self.proof.exclude_probe(10, absolute)
        self.assertEqual(self.proof.deadline, absolute)
        self.assertEqual(self.wall.deadline, absolute)

    def test_already_connected_graph_preempts_probe(self):
        with self.assertRaises(TraceFound):
            self.policy.after_refine(counter(1), history(3, 1), self.proof)
        self.assertFalse(self.policy.events)

    def test_disconnected_edges_alone_do_not_trigger(self):
        self.assertFalse(self.policy.after_refine(counter(10), tuple(edge(i) for i in range(20)), self.proof))
        self.assertFalse(self.policy.after_refine(counter(10), history(7), self.proof))
        self.assertFalse(self.policy.events)

    def test_miss_keeps_history_and_requires_fresh_frontier(self):
        loop = counter(100)
        first = history(8, 100)
        miss = dict(status="UNKNOWN", reason="slice expired", replay_ms=0.0)
        with patch("loopinv.scheduling.accelerated_bmc", return_value=miss) as probe:
            self.assertFalse(self.policy.after_refine(loop, first, self.proof))
            self.assertEqual(probe.call_args.args[1], first)
            self.assertFalse(probe.call_args.kwargs["fallback"])
        self.assertFalse(self.policy.after_refine(loop, history(24, 100), self.proof))
        self.assertEqual(len(self.policy.events), 1)
        with patch("loopinv.scheduling.guided_bmc", return_value=miss) as second:
            self.assertFalse(self.policy.after_refine(loop, history(24, 100)+(edge(1),), self.proof))
            self.assertEqual(second.call_args.kwargs["max_depth"], 64)
            self.assertFalse(self.policy.after_refine(loop, history(40, 100)+(edge(1), edge(2)), self.proof))
            self.assertEqual(second.call_count, 1)
        self.assertEqual(len(self.policy.events), 2)
        self.assertEqual([e["extra_ice_ms"] for e in self.policy.events], [0, 2000])
        self.assertAlmostEqual(self.proof.deadline-self.proof.started-self.policy.paused, 4)

    def test_fixed_interleaving_keeps_initial_proof_slice(self):
        loop = counter(10)
        policy = Interleaver(self.wall, 10000, 3, elastic=False)
        self.assertFalse(policy.after_refine(loop, history(8), self.proof))
        self.assertFalse(policy.after_refine(loop, history(24)+(edge(1),), self.proof))
        self.assertEqual([e["bound"] for e in policy.events], [3, 3])
        self.assertEqual([e["extra_ice_ms"] for e in policy.events], [0, 0])
        self.assertAlmostEqual(self.proof.deadline-self.proof.started-policy.paused, 2)

    def test_extension_respects_original_linear_limit(self):
        b = LinearBudget(2000, (1000,))
        b.begin(b.started)
        b.exclude_probe(0.15, self.wall.deadline, 2000)
        self.assertAlmostEqual(b.global_deadline-b.started, 4.15)
        self.assertAlmostEqual(b.deadline-b.started, 1.15)

    def test_probe_context_preserves_explicit_exit_and_replay(self):
        loop = parse_loop(dict(variables=["x"], pre="x==0", guard="True", exit="x==100",
                               branches=[dict(updates={"x":"x+1"})], post="False"))
        copy = isolated_loop(loop)
        self.assertIsNot(copy.state[0].ctx, loop.state[0].ctx)
        self.assertIs(copy.exit_condition.ctx, copy.state[0].ctx)
        answer = accelerated_bmc(copy, (), fallback=False)
        self.assertEqual(answer["depth"], 100)
        check_trace(loop, answer["trace"])

    def test_second_probe_can_recover_when_first_runs_out(self):
        loop = counter(10)
        with patch("loopinv.scheduling.accelerated_bmc", return_value=dict(
                status="UNKNOWN", reason="slice expired", replay_ms=0.0)):
            self.assertFalse(self.policy.after_refine(loop, history(8), self.proof))
        self.assertTrue(self.policy.after_refine(loop, history(24)+(edge(1),), self.proof))
        self.assertEqual(self.policy.winner["depth"], 10)
        self.assertFalse(self.policy.events[-1]["extra_ice_ms"])
        check_trace(loop, self.policy.winner["trace"])

    def test_late_certificate_discarded(self):
        with patch("loopinv.scheduling.monotonic", side_effect=[self.wall.started, self.wall.started+0.2]):
            self.assertFalse(self.policy.after_refine(counter(10), history(8), self.proof))
        self.assertIsNone(self.policy.winner)
        self.assertEqual(self.policy.events[0]["reason"], "slice expired")

    def test_early_hit_and_accounting(self):
        loop = load_loop(EXAMPLE)
        answer, snapshot = verify.run_guided(loop, "schedule")
        self.assertEqual((answer["status"], answer["depth"]), ("VIOLATED", 100000))
        self.assertEqual(answer["phase"], "probe")
        self.assertEqual(len(snapshot.examples), answer["events"][0]["samples"])
        self.assertEqual(answer["queries"], answer["ice_queries"]+answer["probe_queries"])
        self.assertEqual(answer["probe_queries"], answer["events"][0]["queries"])
        self.assertEqual(answer["search_ms"], 0)
        self.assertLessEqual(answer["ice_ms"]+answer["probe_ms"], answer["elapsed_ms"]+0.002)
        check_trace(loop, answer["trace"])
        snapshot.validate(loop)

    def test_miss_resumes_same_learner_then_completes(self):
        loop = load_loop(EXAMPLE)
        prefixes = []

        def miss(_, samples, **kwargs):
            prefixes.append(samples)
            return dict(status="UNKNOWN", reason="slice expired", replay_ms=0.0)

        with patch("loopinv.scheduling.accelerated_bmc", side_effect=miss):
            r, snapshot = verify.run_guided(loop, "schedule")
        self.assertEqual(r["status"], "VIOLATED")
        self.assertEqual(snapshot.examples[:len(prefixes[0])], prefixes[0])
        self.assertGreater(len(snapshot.examples), len(prefixes[0]))
        self.assertEqual(r["queries"], r["ice_queries"]+r["probe_queries"]+r["search_queries"])
        check_trace(loop, r["trace"])

    def test_zero_depth_bound_and_immediate_property(self):
        self.assertEqual(verify.solve(counter(0), "schedule", max_depth=0)["depth"], 0)
        r = verify.solve(counter(1), "schedule", max_depth=0)
        self.assertEqual((r["status"], r["trace"]), ("UNKNOWN", None))
        safe = counter(10, "True")
        answer = verify.solve(safe, "schedule")
        self.assertEqual((answer["phase"], answer["events"], answer["status"]), ("ice", [], "PROVED"))
        verify_proof(safe, answer["invariant"])

    def test_frozen_history_and_disabled_fallback_rejected(self):
        loop = counter(10)
        for kwargs in (dict(snapshot=Snapshot.capture(loop, ())), dict(fallback=False),
                       dict(max_depth=-1), dict(timeout_ms=0)):
            with self.assertRaises(ValueError):
                verify.run_guided(loop, "schedule", **kwargs)

    def test_cli_exports_replayable_evidence_and_actual_history(self):
        with tempfile.TemporaryDirectory() as tmp:
            trace, snap = (Path(tmp)/name for name in ("trace.json", "history.json"))
            with redirect_stdout(io.StringIO()) as out:
                verify.main([str(EXAMPLE), "--method", "schedule", "--trace-out", str(trace),
                             "--snapshot-out", str(snap)])
            r = json.loads(out.getvalue())
            loop = load_loop(EXAMPLE)
            check_trace(loop, json.loads(trace.read_text()))
            loaded = Snapshot.load(loop, json.loads(snap.read_text()))
            self.assertEqual(len(loaded.examples), r["samples"])
            self.assertEqual(r["strategy"], "schedule")

    def test_archive_rejects_bad_accounting_and_contradictory_evidence(self):
        loop = counter(1)
        row = verify.solve(loop, "schedule")
        row.update(method="schedule", events=json.dumps(row["events"]), trace=json.dumps(row["trace"]))
        scheduling_report.validate(loop, row, "VIOLATED")
        for mutation in [dict(queries=1000000), dict(elapsed_ms=10001), dict(trace=""),
                         dict(invariant="True"), dict(depth=100), dict(phase="probe")]:
            with self.assertRaises(ValueError):
                scheduling_report.validate(loop, dict(row, **mutation), "VIOLATED")
        with self.assertRaises(ValueError):
            scheduling_report.validate(loop, row, "PROVED")
