import json
import unittest
from dataclasses import replace

from evaluation.guidance_report import validate_join, validate_prediction
from loopinv.depth import DEPTH_MODES, fixed_coordinates, predict_gaps, progress_forms
from loopinv.graph import CounterexampleGraph
from loopinv.guided import guided_bmc
from loopinv.history import Snapshot
from loopinv.ice import Counterexample
from loopinv.model import parse_loop
from loopinv.trace import check_trace


def start(*values):
    return Counterexample("initialization", values)


def end(*values):
    return Counterexample("exit", values)


def step(a, b):
    return Counterexample("preservation", (a,), (b,))


def counter(delta=1):
    return parse_loop(dict(variables=["x"], pre="x == 0", guard="True", exit=f"x == {100*delta}",
                           post="False", branches=[dict(updates={"x": f"x+({delta})"})]))


def archive(r):
    return {k: json.dumps(v) if k in {"trace", "progress", "predicted_gaps"} else v
            for k, v in r.items()}


class DepthTests(unittest.TestCase):
    def test_one_shot_reuses_both_paths_for_signed_strides(self):
        for delta in (1, 6, -3):
            loop = counter(delta)
            history = [start(0), *(step(i*delta, (i+1)*delta) for i in range(33)),
                       step(99*delta, 100*delta), end(100*delta)]
            snap = Snapshot.capture(loop, history)
            snap.validate(loop)
            for mode in DEPTH_MODES:
                r = guided_bmc(loop, snap, mode, fallback=False, max_depth=100)
                self.assertEqual((r["via"], r["predicted_gaps"], r["queries"]), ("guided", [66], 1))
                self.assertEqual((r["prefix"], r["gap"], r["suffix"]), (33, 66, 1))
                self.assertEqual(r["trace"]["states"], [[i*delta] for i in range(101)])
                check_trace(loop, r["trace"])
                limited = guided_bmc(loop, snap, mode, fallback=False, max_depth=99)
                self.assertEqual((limited["status"], limited["queries"]), ("UNKNOWN", 0))

    def test_only_a_linear_combination_has_constant_progress(self):
        loop = parse_loop(dict(variables=["x", "y"], pre="x==0 and y==0", guard="x+y < 4",
                               post="False", branches=[dict(updates={"x": "x+1"}),
                                                       dict(updates={"y": "y+1"})]))
        self.assertEqual(progress_forms(loop), (((1, 1), 1),))
        self.assertEqual(fixed_coordinates(loop, [(0, 0)]), {})
        r = guided_bmc(loop, (start(0, 0), end(1, 3)), "depth", fallback=False)
        self.assertEqual((r["gap"], r["guided_queries"]), (4, 1))
        check_trace(loop, r["trace"])

    def test_affine_matrix_and_read_only_coordinate(self):
        loop = parse_loop(dict(variables=["x", "y", "n"], pre="x==0 and y==0 and n==4",
                               guard="x+y < n", post="False",
                               branches=[dict(updates={"x": "y+1", "y": "x"})]))
        self.assertEqual(progress_forms(loop), (((1, 1, 0), 1),))
        self.assertEqual(fixed_coordinates(loop, [(0, 0, 4)]), {2: (4, 0)})
        r = guided_bmc(loop, (start(0, 0, 4), end(2, 2, 4)), "depth", fallback=False)
        self.assertEqual(r["trace"]["states"][-1], [2, 2, 4])

    def test_inconsistent_clocks_fractional_and_backward_lengths(self):
        graph = CounterexampleGraph([start(0, 0), end(2, 4), end(4, 6), end(1, 1), end(-2, -4)])
        forms = (((1, 0), 2), ((0, 1), 4))
        self.assertEqual(predict_gaps(forms, graph, graph.forward, graph.backward, 10), [1])
        self.assertEqual(predict_gaps(forms, graph, graph.forward, graph.backward, 0), [])

    def test_bad_anchor_does_not_cut_off_real_counterexample(self):
        loop = parse_loop(dict(variables=["x"], pre="x==0", guard="x<6", post="False",
                               branches=[dict(updates={"x": "x+2"})]))
        history = (start(0), end(7))
        Snapshot.capture(loop, history).validate(loop)
        r = guided_bmc(loop, history, "depth", max_depth=3)
        self.assertEqual((r["via"], r["predicted_gaps"], r["plain_queries"]), ("fallback", [], 4))
        self.assertEqual(r["trace"]["states"][-1], [6])

    def test_variable_step_and_missing_syntax_use_plain_fallback(self):
        loop = parse_loop(dict(variables=["x"], pre="x==0", guard="x<3", post="False",
                               branches=[dict(updates={"x": "x+1"}), dict(updates={"x": "x+2"})]))
        for value in (loop, replace(loop, syntax=None)):
            self.assertFalse(progress_forms(value))
            r = guided_bmc(value, (start(0), end(3)), "depth", max_depth=3)
            self.assertEqual((r["via"], r["guided_queries"], r["depth"]), ("fallback", 0, 2))

    def test_intermediate_guard_still_enforced(self):
        loop = parse_loop(dict(variables=["x"], pre="x==0", guard="x!=2", exit="x==5", post="False",
                               branches=[dict(updates={"x": "x+1"})]))
        for mode in DEPTH_MODES:
            r = guided_bmc(loop, (start(0), end(5)), mode, max_depth=5)
            self.assertEqual((r["status"], r["guided_unsat"], r["plain_queries"]), ("UNKNOWN", 1, 6))
            self.assertIsNone(r["trace"])

    def test_distinct_endpoint_pairs_and_fresh_second_query(self):
        loop = parse_loop(dict(variables=["x", "y"], pre="x==0 and y==0", guard="x<3",
                               exit="x==1 or x==3", post="False",
                               branches=[dict(updates={"x": "x+1", "y": "x"})]))
        history = (start(0, 0), end(1, 30), end(1, 31), end(3, 2))
        Snapshot.capture(loop, history).validate(loop)
        graph = CounterexampleGraph(history)
        for mode in DEPTH_MODES:
            r = guided_bmc(loop, history, mode, fallback=False)
            self.assertEqual((r["predicted_gaps"], r["gap"], r["queries"]), ([1, 3], 3, 2))
            row = archive(r)
            validate_prediction(loop, graph, row)
            validate_join(loop, graph, mode, row)
            for bad in [dict(row, predicted_gaps="[3]"), dict(row, progress="[]")]:
                with self.assertRaises(ValueError):
                    validate_prediction(loop, graph, bad)
            with self.assertRaises(ValueError):
                validate_join(loop, graph, mode, dict(row, guided_queries=1))

    def test_multiple_possible_starts_never_fix_a_varying_value(self):
        loop = parse_loop(dict(variables=["x"], pre="x==0 or x==5", guard="x<7", post="False",
                               branches=[dict(updates={"x": "x+1"})]))
        self.assertEqual(fixed_coordinates(loop, [(0,), (5,)]), {})
        r = guided_bmc(loop, (start(0), start(5), end(7)), "depth", fallback=False)
        self.assertEqual((r["predicted_gaps"], r["trace"]["states"]), ([2, 7], [[5], [6], [7]]))
