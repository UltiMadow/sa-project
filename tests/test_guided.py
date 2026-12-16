import io
import json
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

import z3

from evaluation.guidance_report import validate_join
from loopinv import verify
from loopinv.bmc import Unrolling
from loopinv.depth import SCHEDULED_MODES
from loopinv.graph import CounterexampleGraph
from loopinv.guided import STRATEGIES, _membership, guided_bmc
from loopinv.history import Snapshot
from loopinv.ice import Budget, Counterexample, SearchStopped
from loopinv.model import parse_loop
from loopinv.synthesis import synthesize
from loopinv.trace import check_trace

SPEC = dict(variables=["x"], pre="x == 0", guard="x < 6", branches=[dict(updates={"x": "x+1"})],
            post="x != 6")


def pos(x):
    return Counterexample("initialization", (x,))


def edge(x, y):
    return Counterexample("preservation", (x,), (y,))


def neg(x):
    return Counterexample("exit", (x,))


HISTORY = (pos(0), edge(0, 1), edge(1, 2), edge(5, 6), neg(6))


class GraphTests(unittest.TestCase):
    def setUp(self):
        self.loop = parse_loop(SPEC)

    def test_both_directions_multi_source_cycles_and_duplicates(self):
        graph = CounterexampleGraph(HISTORY + (edge(0, 1), edge(2, 0), edge(5, 5), pos(7),
                                               edge(7, 2), edge(3, 4), edge(4, 5), neg(9), edge(3, 9)))
        self.assertEqual(graph.prefix((2,)), [(7,), (2,)])
        self.assertEqual(graph.suffix((3,)), [(3,), (9,)])
        self.assertEqual(graph.suffix((4,)), [(4,), (5,), (6,)])
        self.assertEqual(graph.statistics()["edges"], 9)
        self.assertIsNone(graph.complete())
        self.assertNotIn((5,), graph.forward)
        self.assertNotIn((2,), graph.backward)

    def test_frontiers_remain_full_tuples_and_bound_endpoint_count(self):
        graph = CounterexampleGraph(HISTORY)
        self.assertEqual(graph.endpoints(self.loop, "bidirectional", 8, 6), ([(2,)], [(5,)]))
        g = CounterexampleGraph((pos(0), edge(0, 1), edge(0, 2), edge(0, 3), neg(5)))
        self.assertEqual(len(g.endpoints(self.loop, "prefix", 2, 6)[0]), 2)
        x, y = z3.Ints("x y")
        solver = z3.Solver()
        solver.add(_membership((x, y), [(1, 0), (0, 1)], {}, None), x == 1, y == 1)
        self.assertEqual(solver.check(), z3.unsat)

    def test_read_only_parameter_filters_incompatible_anchors(self):
        loop = parse_loop(dict(SPEC, variables=["x", "n"]))
        history = (Counterexample("initialization", (0, 3)), Counterexample("exit", (6, 4)))
        graph = CounterexampleGraph(history)
        self.assertEqual(graph.endpoints(loop, "bidirectional", 8, 6), ([], []))
        result = guided_bmc(loop, history, max_depth=6, fallback=False)
        self.assertEqual((result["status"], result["queries"]), ("UNKNOWN", 0))
        fallback = guided_bmc(loop, history, max_depth=6)
        self.assertEqual((fallback["via"], fallback["depth"]), ("fallback", 6))

    def test_ice_history_is_immutable_and_replayable(self):
        raw = synthesize(self.loop, mode="adaptive", recover_traces=True, max_rounds=4)
        self.assertIsInstance(raw.history, tuple)
        self.assertGreater(len(raw.history), 0)
        snap = Snapshot.capture(self.loop, raw.history)
        snap.validate(self.loop)
        self.assertEqual(Snapshot.load(self.loop, json.loads(json.dumps(snap.export()))), snap)

    def test_no_future_samples_and_no_future_graph_hit(self):
        stream = iter(HISTORY + (edge(2, 3), edge(3, 4), edge(4, 5)))
        snap = Snapshot.capture(self.loop, stream, 5)
        self.assertEqual(next(stream), edge(2, 3))
        late = snap.export()
        late["examples"].append(["invalid-later-sample"])
        self.assertEqual(Snapshot.load(self.loop, late, 5), snap)
        self.assertEqual(Snapshot.load(self.loop, late, 0).examples, ())
        with self.assertRaises(ValueError):
            Snapshot.load(self.loop, late)
        full = HISTORY + (edge(2, 3), edge(3, 4), edge(4, 5))
        self.assertEqual(guided_bmc(self.loop, snap)["via"], "guided")
        self.assertEqual(guided_bmc(self.loop, full)["via"], "graph")

    def test_reject_bad_shape_wrong_input_and_fabricated_examples(self):
        snap = Snapshot.capture(self.loop, HISTORY)
        for row in [["initialization", [False], None], ["exit", [], None],
                    ["exit", [1], [2]], ["preservation", [1], None], ["unknown", [1], None]]:
            with self.assertRaises(ValueError):
                Snapshot.load(self.loop, dict(snap.export(), examples=[row]))
        bad = parse_loop(dict(SPEC, guard="x < 7"))
        with self.assertRaises(ValueError):
            Snapshot.load(bad, snap.export())
        for sample in (pos(1), neg(4), edge(0, 3)):
            with self.assertRaises(ValueError):
                Snapshot.capture(self.loop, [sample]).validate(self.loop)
        forged = guided_bmc(self.loop, (pos(0), edge(0, 6), neg(6)))
        self.assertEqual((forged["status"], forged["trace"]), ("UNKNOWN", None))


class SearchTests(unittest.TestCase):
    def setUp(self):
        self.loop = parse_loop(SPEC)

    def test_exact_gaps_and_independent_replay(self):
        lengths = dict(plain=(0, 6, 0), prefix=(2, 4, 0), suffix=(0, 5, 1),
                       bidirectional=(2, 3, 1), depth=(2, 3, 1))
        lengths.update(dict.fromkeys(SCHEDULED_MODES, lengths["depth"]))
        for mode in STRATEGIES:
            with self.subTest(mode=mode):
                r = guided_bmc(self.loop, HISTORY, mode, fallback=False, max_depth=6)
                self.assertEqual(r["status"], "VIOLATED")
                self.assertEqual((r["prefix"], r["gap"], r["suffix"]), lengths[mode])
                self.assertEqual(r["queries"], 1 if mode in SCHEDULED_MODES else lengths[mode][1]+1)
                self.assertEqual(r["trace"]["states"], [[i] for i in range(7)])
                self.assertEqual(r["trace"]["source"], "bmc" if mode == "plain" else mode)
                check_trace(self.loop, r["trace"])

    def test_audit_rejects_invented_reuse_on_a_real_trace(self):
        graph = CounterexampleGraph(HISTORY)
        r = guided_bmc(self.loop, HISTORY, max_depth=6)
        row = dict(r, trace=json.dumps(r["trace"]))
        validate_join(self.loop, graph, "bidirectional", row)
        # Preserve the full depth, query count and valid concrete execution.
        # The new prefix, however, is not the one selected from this snapshot.
        with self.assertRaisesRegex(ValueError, "prefix"):
            validate_join(self.loop, graph, "bidirectional", dict(row, prefix=1, suffix=2))
        with self.assertRaisesRegex(ValueError, "suffix"):
            validate_join(self.loop, CounterexampleGraph(HISTORY[:-2] + (neg(6),)),
                          "bidirectional", row)

    def test_sat_without_completed_replay_is_unknown(self):
        for strategy in STRATEGIES:
            with self.subTest(strategy=strategy):
                with patch("loopinv.guided.certify", side_effect=SearchStopped("replay timeout")):
                    result = guided_bmc(self.loop, HISTORY, strategy, max_depth=6)
                self.assertEqual(result["reason"], "replay timeout")
                self.assertEqual((result["status"], result["trace"], result["via"]),
                                 ("UNKNOWN", None, "none"))

    def test_depth_limit_is_on_whole_trace_not_gap(self):
        for mode in STRATEGIES:
            for fallback in (False, True):
                r = guided_bmc(self.loop, HISTORY, mode, max_depth=5, fallback=fallback)
                self.assertEqual((r["status"], r["trace"]), ("UNKNOWN", None))
        full = HISTORY + (edge(2, 3), edge(3, 4), edge(4, 5))
        self.assertEqual(guided_bmc(self.loop, full, max_depth=2)["status"], "UNKNOWN")

    def test_zero_step_and_zero_gap(self):
        direct = parse_loop(dict(SPEC, exit="x == 0", post="False"))
        graph = guided_bmc(direct, (pos(0), neg(0)), max_depth=0)
        self.assertEqual((graph["via"], graph["depth"], graph["queries"]), ("graph", 0, 0))
        for mode, history in [("prefix", [pos(0)]), ("suffix", [neg(0)])]:
            r = guided_bmc(direct, history, mode, max_depth=0)
            self.assertEqual((r["via"], r["depth"], r["gap"]), ("guided", 0, 0))
            check_trace(direct, r["trace"])

    def test_unsat_restricted_path_does_not_exclude_ordinary_path(self):
        loop = parse_loop(dict(SPEC, guard="x < 2", post="False", branches=[
            dict(when="x >= 0", updates={"x": "x+1"}), dict(updates={"x": "-1"})]))
        history = (pos(0), edge(0, -1), neg(2))
        attempt = guided_bmc(loop, history, max_depth=2, fallback=False)
        self.assertEqual((attempt["status"], attempt["last_unsat"]), ("UNKNOWN", -1))
        recovered = guided_bmc(loop, history, max_depth=2)
        self.assertGreater(recovered["guided_unsat"], 0)
        self.assertEqual((recovered["via"], recovered["plain_queries"]), ("fallback", 3))
        self.assertEqual(recovered["trace"]["states"], [[0], [1], [2]])
        check_trace(loop, recovered["trace"])

    def test_guided_timeout_has_fresh_unrestricted_solver_same_budget(self):
        original = Unrolling.probe
        budgets = []

        def interrupt(search, budget, *args, **kwargs):
            budgets.append(budget)
            if kwargs.get("deadline") is not None:
                raise SearchStopped("guided slice expired")
            return original(search, budget, *args, **kwargs)

        with patch.object(Unrolling, "probe", interrupt):
            r = guided_bmc(self.loop, HISTORY, max_depth=6)
        self.assertEqual((r["guide_stop"], r["via"]), ("guided slice expired", "fallback"))
        self.assertEqual(len(set(map(id, budgets))), 1)
        self.assertEqual(guided_bmc(self.loop, HISTORY, budget=Budget(0))["status"], "UNKNOWN")

    def test_unsuccessful_search_never_proves_safety(self):
        safe = parse_loop(dict(SPEC, post="x == 6"))
        for mode in STRATEGIES:
            self.assertEqual(guided_bmc(safe, HISTORY[:3], mode, max_depth=7)["status"], "UNKNOWN")
        self.assertEqual(verify.run_guided(safe, "prefix")[0]["status"], "PROVED")
        for settings in [dict(max_depth=-1), dict(max_endpoints=0), dict(strategy="invalid")]:
            with self.assertRaises(ValueError):
                guided_bmc(self.loop, HISTORY, **settings)

    def test_cli_reuses_snapshot_with_limit(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            src, data, trace, limited = (root / f"{name}.json" for name in ("in", "data", "trace", "limited"))
            src.write_text(json.dumps(SPEC))
            data.write_text(json.dumps(Snapshot.capture(self.loop, HISTORY + (edge(2, 3),)).export()))
            with redirect_stdout(io.StringIO()) as output:
                verify.main([str(src), "--method", "bidirectional", "--snapshot-in", str(data),
                             "--history-limit", "5", "--snapshot-out", str(limited), "--trace-out", str(trace),
                             "--no-fallback"])
            result = json.loads(output.getvalue())
            self.assertEqual((result["via"], result["gap"], result["ice_ms"]), ("guided", 3, 0))
            self.assertEqual(len(json.loads(limited.read_text())["examples"]), 5)
            check_trace(self.loop, json.loads(trace.read_text()))
