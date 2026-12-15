import io
import json
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

from loopinv import bmc, verify
from loopinv.ice import Budget, Counterexample, SearchStopped
from loopinv.model import parse_loop
from loopinv.synthesis import synthesize
from loopinv.trace import TraceFound, certify, check_trace, find_path


SPEC = dict(variables=["x", "y"], pre="x == 1 and y == 2", guard="x < 2",
            branches=[dict(updates={"x": "x+3"}), dict(when="x > 0", updates={"x": "y", "y": "x"})],
            post="y == 2")


def counter(depth, post="False"):
    return parse_loop(dict(variables=["i"], pre="i == 0", guard=f"i < {depth}",
                           branches=[dict(updates={"i": "i+1"})], post=post))


class TraceTests(unittest.TestCase):
    def setUp(self):
        self.loop = parse_loop(SPEC)
        self.path = [(1, 2), (2, 1)]
        self.trace = certify(self.loop, self.path, "ice-graph", Budget(10000))

    def test_graph_shortest_multi_source_with_cycles(self):
        history = [Counterexample("initialization", (0,)), Counterexample("initialization", (4,)),
                   Counterexample("exit", (3,))]
        for x, y in [(0, 1), (1, 0), (1, 1), (1, 2), (2, 3), (0, 1), (4, 3)]:
            history.append(Counterexample("preservation", (x,), (y,)))
        self.assertEqual(find_path(history), [(4,), (3,)])
        self.assertEqual(find_path(history[:-1]), [(0,), (1,), (2,), (3,)])
        self.assertEqual(find_path(history + [Counterexample("exit", (0,))]), [(0,)])

    def test_disconnected_negative_unreachable_source_and_partial_states(self):
        history = [Counterexample("initialization", (0, 1)), Counterexample("exit", (3, 2)),
                   Counterexample("preservation", (0, 2), (3, 2)),
                   Counterexample("preservation", (0, 1))]
        self.assertIsNone(find_path(history))
        self.assertIsNone(find_path(history[1:]))
        self.assertIsNone(find_path([]))

    def test_replay_overlapping_branches_and_parallel_updates(self):
        self.assertEqual(self.trace["branches"], [2])
        check_trace(parse_loop(SPEC), json.loads(json.dumps(self.trace)))
        # Both branches are enabled. Only the second implements this exact swap.
        with self.assertRaises(ValueError):
            check_trace(self.loop, dict(self.trace, branches=[1]))
        with self.assertRaises(ValueError):
            check_trace(self.loop, dict(self.trace, states=[[1, 2], [2, 2]]))

    def test_reject_bad_fields_and_input_mismatch(self):
        for changes in (dict(states=[]), dict(depth=0), dict(depth=True), dict(branches=[True]),
                        dict(branches=[3]), dict(branches=[0]), dict(branches=[]), dict(branches=None),
                        dict(states=[[1], [2]]), dict(states=[[True, 2], [2, 1]]),
                        dict(states=[[1.0, 2], [2, 1]]), dict(states=[[0, 2], [2, 1]]),
                        dict(source="unknown"), dict(program_sha256=""), dict(variables=["y", "x"])):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                check_trace(self.loop, dict(self.trace, **changes))
        with self.assertRaises(ValueError):
            check_trace(parse_loop(dict(SPEC, guard="x <= 1")), self.trace)

    def test_guard_branch_exit_and_post_checked_separately(self):
        disabled = [SPEC["branches"][0], dict(SPEC["branches"][1], when="x == 2")]
        for spec in (dict(SPEC, guard="False"), dict(SPEC, branches=disabled), dict(SPEC, exit="False"),
                     dict(SPEC, post="True")):
            with self.subTest(spec=spec), self.assertRaises(ValueError):
                certify(parse_loop(spec), self.path, "ice-graph", Budget(10000))

    def test_explicit_exit_overlaps_guard_at_depth_zero(self):
        loop = parse_loop(dict(SPEC, exit="x == 1 and y == 2", post="False"))
        result = synthesize(loop, mode="adaptive", recover_traces=True)
        self.assertEqual(result.status, "VIOLATED")
        self.assertEqual(result.trace["source"], "ice-graph")
        self.assertEqual(result.trace["depth"], 0)
        check_trace(loop, result.trace)
        self.assertEqual(synthesize(loop, mode="adaptive").status, "UNKNOWN")

    def test_underdetermined_bad_exit_can_need_the_short_query(self):
        # The negative example may have y != 2. Do not merge it with (1, 2).
        loop = parse_loop(dict(SPEC, exit="x == 1", post="False"))
        result = synthesize(loop, mode="adaptive-linear", recover_traces=True)
        self.assertEqual(result.status, "VIOLATED")
        self.assertEqual(result.trace["states"], [[1, 2]])
        check_trace(loop, result.trace)

    def test_fail_closed_unchecked_or_incomplete_evidence(self):
        for failure in (SearchStopped("conflicting ICE examples"), TraceFound([(1, 2)], "ice-graph"),
                        TraceFound([(1,)], "short-trace")):
            with patch("loopinv.adaptive.AdaptiveIceSearch.select", side_effect=failure):
                result = synthesize(self.loop, mode="adaptive", recover_traces=True)
                self.assertEqual((result.status, result.trace), ("UNKNOWN", None))
        with self.assertRaises(SearchStopped):
            check_trace(self.loop, self.trace, Budget(0))
        with patch("loopinv.synthesis.certify", side_effect=SearchStopped("time budget exhausted")):
            self.assertEqual(verify.solve(counter(0))["status"], "UNKNOWN")

    def test_no_safety_claim_on_early_stop(self):
        result = synthesize(counter(4), mode="adaptive", recover_traces=True, max_rounds=1)
        self.assertEqual((result.status, result.trace), ("UNKNOWN", None))
        self.assertEqual(verify.solve(counter(4, "i == 4"))["status"], "PROVED")
        with self.assertRaises(ValueError):
            synthesize(counter(1), mode="guard", recover_traces=True)


class BmcTests(unittest.TestCase):
    def test_inclusive_depth_and_no_shortcut(self):
        for d in (0, 1, 2, 5, 25, 100):
            loop = counter(d)
            result = bmc.check(loop, d)
            self.assertEqual((result.status, result.last_unsat), ("VIOLATED", d-1))
            self.assertEqual(result.trace["depth"], d)
            self.assertEqual(result.queries["verification"], d+1)
            check_trace(loop, result.trace)
            if d:
                shorter = bmc.check(loop, d-1)
                self.assertEqual((shorter.status, shorter.last_unsat), ("UNKNOWN", d-1))

    def test_no_proof_from_unsat_and_disabled_transitions(self):
        for loop in (counter(4, "i == 4"), parse_loop(dict(SPEC, branches=[dict(when="False", updates={})])),
                     parse_loop(dict(SPEC, pre="False"))):
            result = bmc.check(loop, 6)
            self.assertEqual((result.status, result.trace, result.last_unsat), ("UNKNOWN", None, 6))

    def test_early_exit_and_branch_selection(self):
        self.assertEqual(bmc.check(parse_loop(SPEC)).trace["branches"], [2])
        overlap = parse_loop(dict(SPEC, exit="x == 1", post="False"))
        self.assertEqual(bmc.check(overlap, 0).trace["states"], [[1, 2]])

    def test_unknown_and_replay_failures_return_no_evidence(self):
        with patch.object(Budget, "check", side_effect=SearchStopped("Z3 returned unknown")):
            result = bmc.check(counter(1))
            self.assertEqual((result.status, result.last_unsat), ("UNKNOWN", -1))
            self.assertIn("unknown", result.reason)
        for err in (SearchStopped("time budget exhausted"), ValueError("invalid branch")):
            with patch("loopinv.bmc.certify", side_effect=err):
                result = bmc.check(counter(1))
                self.assertEqual((result.status, result.trace), ("UNKNOWN", None))
        with self.assertRaises(ValueError):
            bmc.check(counter(1), -1)
        with self.assertRaises(ValueError):
            bmc.check(counter(1), timeout_ms=0)

    def test_cli_roundtrip_and_rejection(self):
        with tempfile.TemporaryDirectory() as folder, redirect_stdout(io.StringIO()) as output:
            path, trace = Path(folder)/"input.json", Path(folder)/"trace.json"
            path.write_text(json.dumps(SPEC), encoding="utf-8")
            verify.main([str(path), "--method", "bmc", "--trace-out", str(trace)])
            self.assertEqual(json.loads(output.getvalue())["status"], "VIOLATED")
            verify.main([str(path), "--check-trace", str(trace)])
            data = json.loads(trace.read_text())
            trace.write_text(json.dumps(dict(data, branches=[1])))
            with redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as cm:
                verify.main([str(path), "--check-trace", str(trace)])
            self.assertNotEqual(cm.exception.code, 0)
