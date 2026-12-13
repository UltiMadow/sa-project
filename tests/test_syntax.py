import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import z3

from loopinv.model import ExpressionParser, parse_loop
from loopinv.shear import Shear, generate_verified
from loopinv.synthesis import (
    Budget, Disjunction, Predicate, restricted_disjunctions, syntax_atoms, synthesize,
)


# The relation between y and z is guaranteed only after the first iteration.
FIRST_STEP = {
    "variables": ["x", "y", "z"],
    "pre": "x == 0",
    "guard": "x < 5",
    "branches": [
        {"when": "z <= y", "updates": {"x": "x + 1", "y": "z"}},
        {"when": "z > y", "updates": {"x": "x + 1"}},
    ],
    "post": "y <= z",
}


class SyntaxTests(unittest.TestCase):
    def test_nested_and_chained_comparisons_preserve_integer_strictness(self):
        parser = ExpressionParser(("x", "y"))
        expression = parser.parse(
            "not (x > 3 or 2*x - y >= 4) and -2 < y <= 7 and x != y", "pre")
        atoms = syntax_atoms(parser, (expression, expression), Budget(2000))
        self.assertEqual(atoms, (
            Predicate((1, 0), 3), Predicate((2, -1), 3),
            Predicate((0, -1), 1), Predicate((0, 1), 7),
            Predicate((1, -1), 0, equality=True, negated=True),
        ))
        for values in ((1, 1), (2, -1), (-2, 8)):
            state = tuple(z3.IntVal(value) for value in values)
            for atom in atoms:
                self.assertEqual(atom.holds(values), z3.is_true(z3.simplify(atom.encode(state))))

    def test_condition_atoms_are_candidates_but_not_entry_exit_pairs(self):
        loop = parse_loop({
            "variables": ["x", "y"], "pre": "x <= 0", "guard": "2*x + y < 5",
            "branches": [{"when": "3*x - y >= 4", "updates": {"x": "x + 1"}}],
            "post": "y >= 0",
        })
        parser = ExpressionParser(loop.names)
        atoms = syntax_atoms(parser, loop.syntax.conditions, Budget(2000))
        self.assertEqual(atoms, (Predicate((2, 1), 4), Predicate((-3, 1), -4)))
        result = synthesize(loop, mode="disjunctive")
        self.assertEqual(result.candidate_counts["disjunctive"], 1)
        self.assertEqual(result.status, "UNKNOWN")

    def test_duplicate_and_reversed_pairs_collapse_to_one_clause(self):
        p, q = Predicate((1, 0), 0), Predicate((0, 1), -2)
        clauses = set(restricted_disjunctions((p, q), (p, q), Budget(2000)))
        self.assertEqual(len(clauses), 1)
        clause = clauses.pop()
        for values in ((0, 0), (1, -3), (2, 0)):
            state = tuple(z3.IntVal(value) for value in values)
            self.assertEqual(clause.holds(values), values[0] <= 0 or values[1] <= -2)
            self.assertEqual(clause.holds(values), z3.is_true(z3.simplify(clause.encode(state))))

    def test_syntax_recovers_affine_shear_without_original_constants(self):
        spec = {
            "variables": ["x", "y"], "pre": "x == 1 and y == 0", "guard": "y < 1000",
            "branches": [{"updates": {"x": "x + y", "y": "y + 1"}}],
            "post": "not (x < y)",
        }
        loop = generate_verified(spec, Shear("y", "x", 3, "s")).variant
        self.assertEqual(synthesize(loop, mode="guard-branch").status, "UNKNOWN")
        result = synthesize(loop, mode="syntax")
        self.assertEqual(result.status, "PROVED")
        self.assertGreater(result.candidate_counts["syntax"], 0)
        self.assertNotIn("disjunctive", result.candidate_counts)
        self.assertIn(Predicate((-4, 1), 0), result.invariant)

    def test_disjunction_recovers_first_step_invariant_before_and_after_shear(self):
        pair = generate_verified(FIRST_STEP, Shear("x", "y", -3, "s"))
        for loop in (pair.original, pair.variant):
            with self.subTest(names=loop.names):
                self.assertEqual(synthesize(loop, mode="syntax").status, "UNKNOWN")
                result = synthesize(loop, mode="disjunctive")
                self.assertEqual(result.status, "PROVED")
                self.assertTrue(any(isinstance(item, Disjunction) for item in result.invariant))
                self.assertEqual(len(result.checks), 3)
                for check in result.checks.values():
                    solver = z3.Solver()
                    solver.add(check)
                    self.assertEqual(solver.check(), z3.unsat)

    def test_zero_iteration_failure_rejects_both_modes(self):
        loop = parse_loop(dict(FIRST_STEP, guard="x < 0"))
        for mode in ("syntax", "disjunctive"):
            result = synthesize(loop, mode=mode)
            self.assertEqual(result.status, "UNKNOWN")
            self.assertFalse(result.checks)

    def test_cli_exports_disjunctive_proof(self):
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "first_step.json"
            source.write_text(json.dumps(FIRST_STEP), encoding="utf-8")
            run = subprocess.run(
                [sys.executable, "-m", "loopinv", str(source), "--mode", "disjunctive",
                 "--proof-dir", directory],
                cwd=Path(__file__).resolve().parents[1], check=True, capture_output=True,
                text=True, timeout=15)
            result = json.loads(run.stdout)
            self.assertEqual(result["status"], "PROVED")
            self.assertIn(" or ", " and ".join(result["invariant"]))
            self.assertEqual(set(result["proof_files"]), {"initialization", "preservation", "exit"})
            for path in result["proof_files"].values():
                solver = z3.Solver()
                solver.from_file(path)
                self.assertEqual(solver.check(), z3.unsat)


if __name__ == "__main__":
    unittest.main()
