import io
import json
import tempfile
import unittest
from contextlib import redirect_stdout
from copy import deepcopy
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

import z3

from evaluation.acceleration_audit import validate_acceleration
from loopinv import verify
from loopinv.acceleration import accelerated_bmc
from loopinv.graph import CounterexampleGraph
from loopinv.ice import Budget, Counterexample, SearchStopped
from loopinv.model import load_loop, parse_loop
from loopinv.trace import InvalidSegment, SEGMENT_SCHEMA, check_trace, program_digest

EXAMPLE = Path(__file__).resolve().parents[1] / "examples" / "accelerated_phases.json"


def counter(n, step=1):
    return parse_loop(dict(variables=["x"], pre="x==0", guard=f"x < {n*step}",
                           branches=[dict(updates={"x": f"x+{step}"})], post="False"))


def witness(loop, initial, segments):
    return dict(schema=SEGMENT_SCHEMA, source="accelerate", variables=list(loop.names),
                program_sha256=program_digest(loop), initial=initial,
                depth=sum(s["repeat"]*len(s["steps"]) for s in segments), segments=segments)


class AccelerationTests(unittest.TestCase):
    def test_large_stride_in_one_query_for_the_whole_segment(self):
        loop = counter(10**8, 6)
        r = accelerated_bmc(loop, (), "accelerate-single", fallback=False)
        self.assertEqual((r["via"], r["depth"]), ("accelerated", 10**8))
        self.assertLess(len(json.dumps(r["trace"])), 500)
        self.assertEqual(r["trace"]["segments"], [dict(steps=[[1, [6]]], repeat=10**8)])
        budget = Budget(2000)
        check_trace(loop, r["trace"], budget)
        self.assertEqual(budget.queries["verification"], 1)

    def test_phase_switch_requires_two_summaries(self):
        loop = load_loop(EXAMPLE)
        one = accelerated_bmc(loop, (), "accelerate-single", fallback=False)
        self.assertEqual((one["status"], one["trace"]), ("UNKNOWN", None))
        multi = accelerated_bmc(loop, (), fallback=False)
        self.assertEqual(multi["acceleration"]["phases"], 2)
        self.assertEqual([v["repeat"] for v in multi["trace"]["segments"]], [50000, 50000])
        check_trace(loop, multi["trace"])

    def test_reset_followed_by_stable_translation(self):
        loop = parse_loop(dict(variables=["x", "y"], pre="x==0 and y==20", guard="x<100000",
                               branches=[dict(updates={"x": "x+1", "y": "0"})], post="y!=0"))
        r = accelerated_bmc(loop, (), fallback=False)
        self.assertEqual((r["depth"], r["acceleration"]["phases"]), (100000, 2))
        check_trace(loop, r["trace"])

    def test_second_difference_proves_the_original_affine_update(self):
        loop = parse_loop(dict(variables=["x", "y"], pre="x==0 and y==0", guard="x<50",
                               branches=[dict(updates={"x": "x+1", "y": "y+x"})], post="y!=1225"))
        r = accelerated_bmc(loop, (), fallback=False)
        trace = r["trace"]
        self.assertEqual(trace["segments"][0]["drift"], [0, 1])
        check_trace(loop, trace)
        trace["segments"][0]["drift"][1] = 2
        with self.assertRaises(InvalidSegment):
            check_trace(loop, trace)

    def test_modular_guards_can_repeat_a_word(self):
        loop = parse_loop(dict(variables=["x", "y"], pre="x==0 and y==0", guard="x<1000000",
                               branches=[dict(updates={"x": "x+1", "y": "y+1"}),
                                         dict(updates={"x": "x+1"})], post="y!=500000"))
        x = loop.state[0]
        loop = replace(loop, transition=z3.Or(*[z3.And(x % 2 == i, branch)
                                               for i, branch in enumerate(loop.transition.children())]))
        r = accelerated_bmc(loop, (), fallback=False)
        self.assertEqual(r["depth"], 1000000)
        self.assertEqual(r["trace"]["segments"][0]["repeat"], 500000)
        check_trace(loop, r["trace"])
        r["trace"]["segments"][0]["steps"].reverse()
        with self.assertRaises(InvalidSegment):
            check_trace(loop, r["trace"])

    def test_invalid_interior_refines_instead_of_false_positive(self):
        loop = parse_loop(dict(variables=["x"], pre="x==0", guard="x<20 and x!=9", exit="x==20",
                               branches=[dict(updates={"x": "x+1"})], post="False"))
        forged = witness(loop, [0], [dict(repeat=20, steps=[[1, [1]]])])
        with self.assertRaises(InvalidSegment) as error:
            check_trace(loop, forged)
        self.assertEqual(error.exception.iteration, 9)
        r = accelerated_bmc(loop, (), "accelerate-single", fallback=False)
        self.assertEqual(r["acceleration"]["refinements"], 1)
        self.assertEqual((r["status"], r["trace"]), ("UNKNOWN", None))

    def test_invalid_interior_branch_even_with_matching_terminal_state(self):
        loop = parse_loop(dict(variables=["x"], pre="x==0", guard="x<9", post="False", branches=[
            dict(when="x!=4", updates={"x": "x+1"}), dict(when="x==4", updates={"x": "x+1"})]))
        bad = witness(loop, [0], [dict(repeat=9, steps=[[1, [1]]])])
        with self.assertRaises(InvalidSegment):
            check_trace(loop, bad)
        r = accelerated_bmc(loop, (), fallback=False)
        self.assertEqual(r["depth"], 9)
        check_trace(loop, r["trace"])

    def test_bound_counts_ice_edges_and_validates_join(self):
        loop = counter(7)
        history = [Counterexample("initialization", (0,)), Counterexample("preservation", (0,), (1,)),
                   Counterexample("preservation", (6,), (7,)), Counterexample("exit", (7,))]
        r = accelerated_bmc(loop, history, max_depth=7, fallback=False)
        self.assertEqual((r["prefix"], r["gap"], r["suffix"]), (1, 5, 1))
        self.assertTrue(r["acceleration"]["anchored"])
        row = dict(r, trace=json.dumps(r["trace"]), acceleration=json.dumps(r["acceleration"]),
                   search_ms=r["elapsed_ms"])
        validate_acceleration(loop, CounterexampleGraph(history), "accelerate", row)
        with self.assertRaises(ValueError):
            validate_acceleration(loop, CounterexampleGraph([]), "accelerate", row)
        limited = accelerated_bmc(loop, history, max_depth=6, fallback=False)
        self.assertEqual(limited["status"], "UNKNOWN")

    def test_zero_step_and_graph_recovery(self):
        loop = counter(0)
        zero = accelerated_bmc(loop, (), max_depth=0)
        self.assertEqual(zero["trace"]["segments"], [])
        check_trace(loop, zero["trace"])
        g = accelerated_bmc(loop, [Counterexample("initialization", (0,)), Counterexample("exit", (0,))])
        self.assertEqual(g["via"], "graph")
        check_trace(loop, g["trace"])

    def test_no_valid_summary_is_not_proof(self):
        loop = counter(10)
        safe = replace(loop, postcondition=z3.BoolVal(True))
        self.assertEqual(accelerated_bmc(safe, (), max_depth=12)["status"], "UNKNOWN")
        r = accelerated_bmc(replace(loop, syntax=None), (), max_depth=10)
        self.assertEqual((r["via"], r["plain_queries"]), ("fallback", 11))
        check_trace(loop, r["trace"])

    def test_timeout_never_issues_a_certificate(self):
        loop = counter(10)
        with patch("loopinv.acceleration.check_trace", side_effect=SearchStopped("check expired")):
            r = accelerated_bmc(loop, (), fallback=False)
            self.assertEqual((r["status"], r["trace"]), ("UNKNOWN", None))
            again = accelerated_bmc(loop, (), max_depth=10)
            self.assertEqual(again["via"], "fallback")
        with self.assertRaises(SearchStopped):
            check_trace(loop, accelerated_bmc(loop, ())["trace"], Budget(0))

    def test_strict_segment_format_and_input_binding(self):
        loop = counter(7)
        valid = accelerated_bmc(loop, ())["trace"]
        for wrong in [dict(depth=True), dict(initial=[False]), dict(initial=[1]), dict(depth=8),
                      dict(program_sha256="wrong"), dict(variables=["y"]), dict(source="bmc"),
                      dict(states=[]), dict(segments=[])]:
            with self.assertRaises(ValueError):
                check_trace(loop, dict(valid, **wrong))
        for item in [dict(repeat=True), dict(repeat=0), dict(repeat=-1), dict(drift=[False]),
                     dict(steps=[]), dict(steps=[[0, [1]]]), dict(steps=[[True, [1]]]),
                     dict(steps=[[1, [True]]]), dict(steps=[[1, [2]]]), dict(steps=[[1, []]])]:
            trace = deepcopy(valid)
            trace["segments"][0].update(item)
            with self.assertRaises(ValueError):
                check_trace(loop, trace)

    def test_cli_round_trip(self):
        with tempfile.TemporaryDirectory() as root:
            path = str(Path(root)/"trace.json")
            with redirect_stdout(io.StringIO()) as out:
                verify.main([str(EXAMPLE), "--method", "accelerate", "--trace-out", path])
            self.assertEqual(json.loads(out.getvalue())["status"], "VIOLATED")
            with redirect_stdout(io.StringIO()) as out:
                verify.main([str(EXAMPLE), "--check-trace", path])
            self.assertEqual(json.loads(out.getvalue())["depth"], 100000)
