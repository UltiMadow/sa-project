import csv
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import z3

from loopinv.challenge import challenges, counted, reset_loop, verify_proof
from loopinv.ice import Predicate
from loopinv.linear import LinearAtom, LinearIceSearch, branch_arms
from loopinv.m33_report import summarize
from loopinv.model import parse_loop
from loopinv.shear import Shear, generate_verified
from loopinv.spacer_benchmark import run_benchmark
from loopinv.suites import case_for, dump
from loopinv.synthesis import synthesize


MODE = "adaptive-linear"


def slope(a=2):
    return counted(["y"], [{"y": f"y + {a}"}, {"y": f"y + {a + 1}"}], f"y >= {a}*n")


class LinearTests(unittest.TestCase):
    def test_symbolic_sample_semantics_match_decoded_atoms(self):
        arm = Predicate((0, 1), 0, equality=True, negated=True)
        for guarded in (0, 1):
            for equality in (False, True):
                atom = LinearAtom(0, 2, (arm,))
                solver = z3.Optimize()
                atom.constrain(solver, 5)
                solver.add(atom.a[0] == -2, atom.a[1] == 1, atom.b == -1,
                           atom.equality == equality, atom.arm == guarded)
                self.assertEqual(solver.check(), z3.sat)
                model = solver.model()
                decoded = atom.decode(model)
                for point in [(0, 0), (1, 0), (2, 3), (-2, -1)]:
                    self.assertEqual(z3.is_true(model.eval(atom.accept(point))), decoded.holds(point))

    def test_fits_missing_inequality_from_replayed_examples(self):
        loop = parse_loop(slope())
        before = synthesize(loop, mode="adaptive")
        self.assertEqual(before.status, "UNKNOWN")
        result = synthesize(loop, mode=MODE)
        self.assertEqual(result.status, "PROVED")
        self.assertEqual(result.linear["prior_expansions"], 3)
        self.assertEqual(result.linear["linear_slots"], 1)
        self.assertGreater(result.linear["linear_queries"], 0)
        self.assertGreater(result.linear["linear_rounds"], 0)
        self.assertIn(Predicate((2, 0, -1), 0), result.invariant)
        verify_proof(loop, result.linear["learned"])

    def test_nonzero_intercept_no_disjunction_budget(self):
        spec = dict(slope(), pre="i == 0 and n >= 0 and y == 5", post="y >= 2*n + 5")
        loop = parse_loop(spec)
        result = synthesize(loop, mode=MODE, max_disjunctions=0, max_linear=1)
        self.assertEqual(result.status, "PROVED")
        self.assertIn(Predicate((2, 0, -1), -5), result.invariant)

    def test_shear_requires_larger_coefficient(self):
        pair = generate_verified(slope(7), Shear("i", "y", 3, "s"))
        result = synthesize(pair.variant, mode=MODE, max_disjunctions=0, max_linear=1)
        self.assertEqual(result.status, "PROVED")
        self.assertIn(Predicate((7, 0, -22), 0), result.invariant)
        limited = synthesize(pair.variant, mode=MODE, max_disjunctions=0, max_linear=1,
                             coefficient_bound=2)
        self.assertEqual(limited.status, "UNKNOWN")
        self.assertFalse(limited.checks)
        self.assertEqual(limited.linear["learned"], "")

    def test_branch_equations_use_two_slots_and_verify(self):
        spec = next(spec for name, spec, _, _ in challenges() if name == "mixed_2_3")
        loop = parse_loop(spec)
        result = synthesize(loop, mode=MODE)
        self.assertEqual(result.status, "PROVED")
        self.assertEqual(result.linear["linear_slots"], 2)
        self.assertIn("mode", result.linear["learned"])
        self.assertLessEqual(result.linear["linear_rounds"], result.rounds)
        verify_proof(loop, " and ".join(p.display(loop.names) for p in result.invariant))

    def test_only_branch_comparisons_become_guards(self):
        spec = slope()
        spec["branches"][0]["when"] = "i != n"
        spec["branches"][1]["when"] = "i >= n"
        loop = parse_loop(dict(spec, exit="i >= n"))
        arms = branch_arms(loop)
        self.assertEqual(len(arms), 2)
        self.assertEqual([a.holds((0, 0, 1)) for a in arms], [True, False])
        self.assertEqual([a.holds((0, 1, 0)) for a in arms], [False, True])

    def test_no_fitting_if_disjunction_already_suffices(self):
        spec, _ = reset_loop(2)
        with patch.object(LinearIceSearch, "check_short_traces", side_effect=AssertionError):
            result = synthesize(parse_loop(spec), mode=MODE)
        self.assertEqual(result.status, "PROVED")
        self.assertEqual(result.linear["linear_queries"], 0)
        self.assertEqual(result.linear["linear_ms"], 0)
        self.assertEqual(result.linear["linear_slots"], 0)

    def test_caps_and_invalid_options(self):
        loop = parse_loop(slope())
        for args in ({"max_linear": -1}, {"coefficient_bound": 0}, {"search": "enumerate"}):
            with self.assertRaises(ValueError):
                synthesize(loop, mode=MODE, **args)
        disabled = synthesize(loop, mode=MODE, max_linear=0)
        self.assertEqual(disabled.status, "UNKNOWN")
        self.assertEqual(disabled.reason, "adaptive disjunction limit reached")
        stopped = synthesize(loop, mode=MODE, max_rounds=1)
        self.assertEqual(stopped.reason, "candidate round budget exhausted")
        self.assertEqual(stopped.linear["linear_queries"], 0)

    def test_wrong_two_step_exit_and_unrestricted_input_directions(self):
        spec, _ = reset_loop(4)
        result = synthesize(parse_loop(spec), mode=MODE)
        self.assertEqual(result.status, "UNKNOWN")
        self.assertEqual(result.reason, "bounded linear candidate space exhausted")
        self.assertEqual(result.linear["linear_rounds"], 0)
        spec["branches"][0]["updates"]["y1"] = "1"
        invalid = synthesize(parse_loop(spec), mode=MODE)
        self.assertEqual(invalid.status, "UNKNOWN")
        self.assertIn("conflicting ICE examples", invalid.reason)
        self.assertFalse(invalid.checks)

    def test_cli_exports_only_concrete_checks(self):
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "slope.json"
            dump(source, slope())
            run = subprocess.run([sys.executable, "-m", "loopinv", str(source), "--mode", MODE,
                                  "--coefficient-bound", "4", "--max-linear", "1",
                                  "--proof-dir", directory], check=True, text=True, capture_output=True)
            data = json.loads(run.stdout)
            self.assertEqual(data["status"], "PROVED")
            self.assertEqual(len(data["proof_files"]), 3)
            for file in data["proof_files"].values():
                solver = z3.Solver()
                solver.from_file(file)
                self.assertNotIn("fit_", solver.sexpr())
                self.assertEqual(solver.check(), z3.unsat)

    def test_paired_benchmark_records_the_gain(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            manifest = root / "one.json"
            dump(manifest, {"coefficients": [3], "cases": [case_for("slope", slope(), "valid")]})
            run_benchmark(manifest, root, 128, 10000, independent_constants=True)
            with (root / "results.csv").open(encoding="utf-8", newline="") as file:
                rows = [row for row in csv.DictReader(file) if row["method"] == MODE]
            self.assertEqual(len(rows), 2)
            for row in rows:
                self.assertEqual(row["status"], "PROVED")
                self.assertTrue(row["learned"])
                self.assertGreater(int(row["linear_queries"]), 0)
            self.assertIn("| 原版 | 1 | 1 | 0 |", (root / "summary.md").read_text(encoding="utf-8"))
            with patch("loopinv.m33_report.DEV", (".",)):
                report = summarize(root)
                self.assertIn("| slope | 原版 | 新增 |", report)
                self.assertIn("| slope | 3 | 新增 |", report)
