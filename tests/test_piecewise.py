import io
import json
import unittest
from contextlib import redirect_stdout
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import z3

from evaluation import piecewise_report, reachability
from loopinv import piecewise, verify
from loopinv.challenge import verify_proof
from loopinv.ice import Budget, Counterexample, SearchStopped
from loopinv.model import load_loop, parse_loop, read_spec
from loopinv.piecewise import PiecewiseGuide, proposals
from loopinv.synthesis import obligations, synthesize, verify as check_candidate
from loopinv.trace import check_trace

EXAMPLE = Path(__file__).resolve().parents[1] / "examples" / "piecewise_window.json"


def prove_tracks(loop):
    pool, partitions = proposals(loop, Budget(2000))
    if not partitions:
        raise AssertionError("no phase boundaries")
    text = " and ".join(c.display(loop.names) for c in pool)
    verify_proof(loop, text)
    return pool, partitions[0]["cuts"]


class PiecewiseTests(unittest.TestCase):
    def test_window_cli_and_export(self):
        with redirect_stdout(io.StringIO()) as out:
            verify.main([str(EXAMPLE), "--method", "piecewise"])
        r = json.loads(out.getvalue())
        self.assertEqual(r["status"], "PROVED")
        self.assertTrue(r["piecewise"]["proved"])
        self.assertEqual(r["piecewise"]["partitions"][0]["cuts"], ["50000000", "100000000"])
        self.assertIn("y == x - 50000000", r["invariant"])
        self.assertEqual(r["probe_queries"], 0)
        verify_proof(load_loop(EXAMPLE), r["invariant"])

    def test_interval_boundary_and_display_match_encoding(self):
        loop = load_loop(EXAMPLE)
        pool, _ = prove_tracks(loop)
        for x, y in [(0, 0), (49999999, 0), (50000000, 0), (50000001, 1),
                     (99999999, 49999999), (100000000, 50000000), (100000001, 50000000)]:
            for wrong in (0, 1):
                point = (x, y+wrong)
                self.assertEqual(all(c.holds(point) for c in pool), not wrong)
                for clause in pool:
                    encoded = clause.encode(tuple(map(z3.IntVal, point)))
                    self.assertEqual(clause.holds(point), z3.is_true(z3.simplify(encoded)))

    def test_no_work_linear_single_branch(self):
        loop = parse_loop(dict(variables=["t"], pre="t==0", guard="t<12", post="t==12",
                               branches=[dict(updates={"t": "t+1"})]))
        self.assertEqual(proposals(loop, Budget(100)), ([], []))
        with self.assertRaises(ValueError):
            synthesize(loop, piecewise=True)
        self.assertNotIn("piecewise", verify.solve(loop, "schedule-fixed"))

    def test_descending_clock_and_strict_integer_rounding(self):
        # 2*i > 5 changes branch precisely when the countdown reaches 2.
        loop = parse_loop(dict(variables=["i", "s"], pre="i==7 and s==2", guard="i>0", post="s==17",
                               branches=[dict(when="2*i > 5", updates={"i":"i-1", "s":"s+3"}),
                                         dict(when="2*i <= 5", updates={"i":"i-1"})]))
        _, cuts = prove_tracks(loop)
        self.assertEqual(cuts, ["-2"])

    def test_strict_and_negated_comparisons_nonzero_origin(self):
        loop = parse_loop(dict(variables=["x", "y"], pre="x==3 and y==9", guard="x<20", post="y==1",
                               branches=[dict(when="not (2*x > 13)", updates={"x":"x+1", "y":"y-2"}),
                                         dict(when="2*x > 13", updates={"x":"x+1"})]))
        _, cuts = prove_tracks(loop)
        self.assertEqual(cuts, ["7"])

    def test_equality_guard_is_one_step_and_reset_is_delayed(self):
        loop = parse_loop(dict(variables=["x", "y"], pre="x==0 and y==12", guard="x<9", post="y==5",
                               branches=[dict(when="x==4", updates={"x":"x+1","y":"1"}),
                                         dict(when="x!=4", updates={"x":"x+1","y":"y+1"})]))
        pool, cuts = prove_tracks(loop)
        self.assertEqual(cuts, ["4", "5"])
        self.assertTrue(all(c.holds((4,16)) and c.holds((5,1)) for c in pool))

    def test_unconstrained_entry_before_reset(self):
        loop = parse_loop(dict(variables=["x", "y"], pre="x==0", guard="True", exit="x==12", post="y==11",
                               branches=[dict(when="x<4", updates={"x":"x+1", "y":"3"}),
                                         dict(when="x>=4", updates={"x":"x+1", "y":"y+1"})]))
        pool, _ = prove_tracks(loop)
        self.assertTrue(all(c.holds((0,12345)) for c in pool))
        self.assertFalse(all(c.holds((1,12345)) for c in pool))

    def test_guard_on_derived_trajectory_refines_partition(self):
        branches = []
        for a in (False, True):
            for b in (False, True):
                when = ("i>=8" if a else "i<8") + " and " + ("j>=30" if b else "j<30")
                branches.append(dict(when=when, updates={"i":"i+1","j":"j+2" if a else "j",
                                                        "k":"k+3" if b else "k"}))
        loop = parse_loop(dict(variables=["i","j","k"], pre="i==0 and j==10 and k==1", guard="True",
                               exit="i==30", post="k==37", branches=branches))
        _, cuts = prove_tracks(loop)
        self.assertEqual(cuts, ["8","18"])

    def test_parameterized_and_renamed_boundaries(self):
        loop = parse_loop(dict(variables=["p","count","tick"], pre="tick==-3 and count==1 and p>=0",
                               guard="True", exit="tick>=3*p+4", post="count==9", branches=[
                                   dict(when="3*p <= tick < 3*p+4",updates={"tick":"tick+1","count":"count+2"}),
                                   dict(when="tick<3*p or tick>=3*p+4",updates={"tick":"tick+1"})]))
        _, cuts = prove_tracks(loop)
        self.assertEqual(cuts, ["3*p","3*p + 4"])

    def test_unordered_or_unsupported_updates_do_not_force_an_action(self):
        loop = parse_loop(dict(variables=["x","y"], pre="x==0 and y==0", guard="x<7", post="y==0",
                               branches=[dict(when="x<4",updates={"x":"x+1","y":"y+1"}),
                                         dict(updates={"x":"x+1"})]))
        self.assertEqual(proposals(loop, Budget(1000)), ([], []))
        r = verify.solve(loop, "piecewise", max_depth=7)
        self.assertEqual(r["status"], "VIOLATED")
        check_trace(loop, r["trace"])

    def test_false_post_cannot_become_a_proof(self):
        loop = parse_loop(dict(read_spec(EXAMPLE), post="y == 50000001"))
        r = verify.solve(loop, "piecewise")
        self.assertFalse(r["piecewise"]["proved"])
        self.assertEqual((r["status"],r["depth"]), ("VIOLATED", 100000000))
        check_trace(loop, r["trace"])

    def test_refinement_removes_assumed_entry_value(self):
        spec = read_spec(EXAMPLE)
        spec.update(variables=["x", "y", "w"], pre="x==0 and y==0 and (w==0 or w==1)")
        for branch in spec["branches"]:
            branch["updates"]["w"] = "w+1"
        loop = parse_loop(spec)
        guide = PiecewiseGuide()
        search = SimpleNamespace(loop=loop, history=[Counterexample("initialization", (0,0,0)),
                                                     Counterexample("exit",(100000000,0,100000000))])
        first = guide.probe(search, Budget(1000))
        self.assertTrue(first)
        feedback = check_candidate(loop, obligations(loop, first), Budget(1000))
        self.assertEqual(feedback, Counterexample("initialization", (0,0,1)))
        search.history.append(feedback)
        second = guide.probe(search, Budget(1000))
        self.assertLess(len(second), len(first))
        self.assertTrue(all(c.holds(feedback.state) for c in second))
        self.assertIsNone(check_candidate(loop, obligations(loop, second), Budget(1000)))

    def test_preservation_feedback_and_negative_cannot_be_ignored(self):
        loop = load_loop(EXAMPLE)
        guide = PiecewiseGuide()
        search = SimpleNamespace(loop=loop, history=[Counterexample("initialization", (0,0)),
                                                     Counterexample("exit", (100000000,-1))])
        bad = z3.And(loop.next_state[0] == 100000000, loop.next_state[1] == -1)
        altered = replace(loop, transition=z3.Or(loop.transition, bad))
        first = guide.probe(search, Budget(1000))
        feedback = check_candidate(altered, obligations(altered, first), Budget(1000))
        self.assertEqual(feedback.phase, "preservation")
        search.history.append(feedback)
        self.assertIsNone(guide.probe(search, Budget(1000)))
        self.assertEqual(guide.stats["stop"], "no separator")

    def test_capped_and_timed_out_attempts_fall_back(self):
        loop = load_loop(EXAMPLE)
        with patch.object(piecewise, "MAX_PHASES", 2):
            self.assertEqual(proposals(loop, Budget(2000)), ([], []))
        guide = PiecewiseGuide()
        search = SimpleNamespace(loop=loop, history=[Counterexample("initialization",(0,0)),
                                                     Counterexample("exit",(100000000,0))])
        with patch.object(piecewise, "proposals", side_effect=SearchStopped("slice expired")):
            self.assertIsNone(guide.probe(search, Budget(500)))
            self.assertEqual(guide.stats["stop"], "slice expired")
            self.assertFalse(guide.stats["proved"])

    def test_original_transition_rejects_syntax_only_guess(self):
        loop = load_loop(EXAMPLE)
        pool, _ = proposals(loop, Budget(1000))
        altered = replace(loop, transition=z3.Or(loop.transition, z3.And(loop.next_state[0] == 100000000,
                                                                        loop.next_state[1] == -1)))
        s = z3.Solver()
        s.add(obligations(altered, pool)["preservation"])
        self.assertEqual(s.check(), z3.sat)

    def test_seven_real_development_proofs_and_audit(self):
        expected = {f"split_{i}_a" for i in (43,44,45,47,48,49,51)}
        cases = [r for r in reachability.load("aeval") if r["name"] in expected]
        self.assertEqual(len(cases), 7)
        for case in cases:
            with self.subTest(name=case["name"]):
                loop = reachability.parse(case["spec"])
                r = verify.solve(loop, "piecewise")
                self.assertEqual(r["status"], "PROVED")
                self.assertTrue(r["piecewise"]["proved"])
                verify_proof(loop, r["invariant"])
                row = dict(r, piecewise=json.dumps(r["piecewise"]))
                piecewise_report.check_attempt(row)
                with self.assertRaises(ValueError):
                    piecewise_report.check_attempt(dict(row, invariant="True"))
