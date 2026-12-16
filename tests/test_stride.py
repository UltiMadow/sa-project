import io
import json
import unittest
from contextlib import redirect_stdout
from dataclasses import replace
from itertools import product
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import z3

from evaluation import reachability, scheduling, stride_report
from loopinv import stride, verify
from loopinv.challenge import verify_proof
from loopinv.congruence import Congruence
from loopinv.ice import Budget, Counterexample, Predicate, SearchStopped
from loopinv.model import load_loop, parse_loop, read_spec
from loopinv.synthesis import obligations, synthesize, verify as verify_candidate
from loopinv.trace import check_trace

EXAMPLE = Path(__file__).resolve().parents[1]/"examples"/"stride_reset.json"


class StrideTests(unittest.TestCase):
    def test_cli_reaches_reset_after_overshoot(self):
        with redirect_stdout(io.StringIO()) as stream:
            verify.main([str(EXAMPLE), "--method", "stride"])
        r = json.loads(stream.getvalue())
        self.assertEqual(r["status"], "PROVED")
        self.assertTrue(r["stride"]["proved"])
        self.assertIn("x <= 102", r["invariant"])
        self.assertIn("(x) % 3 == 0", r["invariant"])
        self.assertIn("y == 0", r["invariant"])
        self.assertEqual(r["stride"]["partitions"][1]["reset"], ["y"])
        verify_proof(load_loop(EXAMPLE), r["invariant"])

    def test_missed_reset_has_real_error_path(self):
        spec = read_spec(EXAMPLE)
        spec["branches"][1]["when"] = "x == 100"
        spec["branches"][2]["when"] = "x > 100"
        spec["exit"] = "x >= 107"
        loop = parse_loop(spec)
        pool, steps = stride.proposals(loop, Budget(1500))
        self.assertFalse(any(s["reset"] for s in steps))
        error = verify_candidate(loop, obligations(loop, pool), Budget(1500))
        self.assertEqual(error.phase, "exit")
        r = verify.solve(loop, "stride")
        self.assertEqual(r["status"], "VIOLATED")
        self.assertFalse(r["stride"]["proved"])
        self.assertEqual(r["trace"]["depth"], 35)
        check_trace(loop, r["trace"])

    def test_division_normalization_all_comparisons_and_signs(self):
        x, y = state = z3.Ints("x y")
        term = (2*x-4)/5
        for test in (term == y, term != y, term < y, y < term, y <= term, term <= y, term > y, y >= term):
            for condition in (test, z3.Not(test)):
                cells = stride._arms(condition, state)
                solver = z3.Solver()
                solver.add(z3.Xor(condition, stride.StrideInvariant(tuple(cells)).encode(state)))
                self.assertEqual(solver.check(), z3.unsat)

    def test_descending_nonunit_progress_and_negative_residues(self):
        loop = parse_loop(dict(variables=["t"], pre="t == 4", guard="t > -100",
                               branches=[dict(when="t > -6", updates={"t": "t - 3"}),
                                         dict(when="t <= -6", updates={"t": "t - 5"})],
                               post="t == -103"))
        pool, _ = stride.proposals(loop, Budget(1000))
        (candidate,) = pool
        verify_proof(loop, candidate.display(loop.names))
        for x in range(-109, 8):
            point = (x,)
            expected = x in (4, 1, -2, -5) or (-103 <= x <= -8 and (x+8) % 5 == 0)
            self.assertEqual(candidate.holds(point), expected)
            self.assertEqual(z3.is_true(z3.simplify(candidate.encode((z3.IntVal(x),)))), expected)

    def test_integer_projection_keeps_stride_residue(self):
        # x = 4*k + 1, -y + k <= 0, k >= 1
        atoms = [Predicate((1, 0, -4), 1, equality=True),
                 Predicate((0, -1, 1), 0), Predicate((0, 0, -1), -1)]
        projected = stride._eliminate(atoms, 2)
        for x in range(-2, 19):
            for y in range(-1, 6):
                self.assertEqual(all(p.holds((x, y, 0)) for p in projected),
                                 x >= 5 and x % 4 == 1 and x <= 4*y+1)

    def test_no_equality_projection_overapproximates_integer_witnesses(self):
        # Bounds on the eliminated counter need not give an integral pivot.
        atoms = [Predicate((2, -3), 4), Predicate((-1, 2), 7)]
        result = stride._eliminate(atoms, 1)
        self.assertEqual(result, (Predicate((1, 0), 29),))
        for x in range(-10, 40):
            for k in range(-8, 25):
                if all(a.holds((x, k)) for a in atoms):
                    self.assertTrue(all(a.holds((x, 0)) for a in result))

    def test_translated_regions_include_concrete_runs(self):
        # Vary both signs, moving thresholds, and preserved/lost congruences.
        pre = (Predicate((1, -1), 1, equality=True), Predicate((0, 1), 3), Congruence((1, 0), 3, 2))
        checked = 0
        for step in product(range(-4, 5), range(-3, 4)):
            if not any(step):
                continue
            for limit, direction in product((-1, 0, 1, 5), ((1, -1), (-1, 0), (2, -3))):
                guard = (Predicate(direction, limit),)
                starts = [(i+1, i) for i in range(-10, 4) if all(a.holds((i+1, i)) for a in pre+guard)]
                if not starts:
                    continue
                image = stride._translate(stride._compact(pre+guard), guard, step)
                for point in starts:
                    for _ in range(12):
                        if not guard[0].holds(point):
                            break
                        point = tuple(x+d for x, d in zip(point, step))
                        self.assertTrue(all(a.holds(point) for a in image), (point, step, guard, image))
                        checked += 1
        self.assertGreater(checked, 8000)

    def test_unsupported_and_bounded_generation_abstain(self):
        original = load_loop(EXAMPLE)
        with patch.object(stride, "MAX_CELLS", 2):
            self.assertEqual(stride.proposals(original, Budget(1000)), ([], []))
        spec = read_spec(EXAMPLE)
        spec["branches"][0]["updates"]["y"] = "x + y"
        self.assertEqual(stride.proposals(parse_loop(spec), Budget(1000)), ([], []))
        with self.assertRaises(ValueError):
            synthesize(original, stride=True)
        budget = Budget(1000)
        self.assertEqual(stride.proposals(load_loop(EXAMPLE.with_name("periodic_counter.json")), budget), ([], []))
        self.assertEqual(budget.queries["generation"], 0)

    def test_original_transition_and_feedback_are_authoritative(self):
        loop = load_loop(EXAMPLE)
        pool, _ = stride.proposals(loop, Budget(1000))
        jump = z3.And(loop.next_state[0] == 1000000, loop.next_state[1] == 1)
        altered = replace(loop, transition=z3.Or(loop.transition, jump))
        error = verify_candidate(altered, obligations(altered, pool), Budget(1000))
        self.assertEqual(error.phase, "preservation")
        search = SimpleNamespace(loop=loop, history=[Counterexample("initialization", (0, 1)), error])
        guide = stride.StrideGuide()
        self.assertIsNone(guide.probe(search, Budget(1500)))
        self.assertEqual(guide.stats["stop"], "no separator")
        with patch.object(stride, "proposals", side_effect=SearchStopped("slice expired")):
            guide = stride.StrideGuide()
            self.assertIsNone(guide.probe(search, Budget(500)))
            self.assertEqual(guide.stats["stop"], "slice expired")

    def test_readonly_mode_skips_before_constructing_arithmetic(self):
        loop = parse_loop(dict(variables=["mode", "x"], pre="x == 0", guard="x < 20",
                               branches=[dict(when="mode == 0", updates={"x": "x + 3"}),
                                         dict(when="mode != 0", updates={"x": "x + 7"})],
                               post="x <= 26"))
        budget = Budget(1000)
        with patch.object(stride, "_arms", side_effect=AssertionError("unexpected normalization")):
            self.assertEqual(stride.proposals(loop, budget), ([], []))
        self.assertEqual(budget.queries["generation"], 0)

    def test_old_guides_keep_priority(self):
        for file, guide in [("periodic_counter.json", "periodic"), ("piecewise_window.json", "piecewise")]:
            loop = load_loop(EXAMPLE.with_name(file))
            r = verify.solve(loop, "stride")
            self.assertTrue(r[guide]["proved"])
            self.assertEqual(r["stride"]["generation_queries"], 0)
            self.assertNotIn("stride", verify.solve(loop, "periodic"))

    def test_six_development_proofs_and_report(self):
        targets = {f"split_{i:02d}_a" for i in (3, 7, 9, 10, 35, 46)}
        cases = [c for c in reachability.load("aeval") if c["name"] in targets]
        self.assertEqual(len(cases), 6)
        for case in cases:
            with self.subTest(name=case["name"]):
                loop = reachability.parse(case["spec"])
                r = verify.solve(loop, "stride")
                self.assertEqual(r["status"], "PROVED")
                self.assertTrue(r["stride"]["proved"])
                verify_proof(loop, r["invariant"])
                row = dict(r, **{k: json.dumps(r[k]) for k in scheduling.GUIDES if k in r})
                stride_report.check_attempt(row)
                with self.assertRaises(ValueError):
                    stride_report.check_attempt(dict(row, invariant="False"))
                r["stride"]["partitions"][0]["source"] = 1
                with self.assertRaises(ValueError):
                    stride_report.check_attempt(dict(row, stride=json.dumps(r["stride"])))

    def test_same_budget_and_no_change_to_archived_settings(self):
        cfg = scheduling.settings("dev", [], compare_stride=True)
        self.assertEqual(list(cfg["profiles"]), ["periodic", "stride"])
        self.assertEqual((cfg["timeout_ms"], cfg["ice_ms"], cfg["extension_ms"]), (10000, 2000, 0))
        self.assertNotIn("stride", scheduling.settings("dev", [], compare_periodic=True))
