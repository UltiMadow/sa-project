import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import z3

from loopinv.model import load_loop
from loopinv.synthesis import (
    Budget, Predicate, SearchStopped, branch_guard_predicates, guard_predicates, obligations, synthesize,
)


ROOT = Path(__file__).resolve().parents[1]
EXAMPLES = ROOT / "examples"


def load_spec(**fields):
    data = {"variables": ["x", "n"], "pre": "x == 0 and n >= 0", "guard": "x < n",
            "branches": [{"updates": {"x": "x + 1"}}], "post": "x == n"}
    data.update(fields)
    with tempfile.TemporaryDirectory() as directory:
        path = Path(directory) / "loop.json"
        path.write_text(json.dumps(data), encoding="utf-8")
        return load_loop(path)


class SynthesisTests(unittest.TestCase):
    def test_update_equalities_improve_fixed_templates(self):
        loop = load_loop(EXAMPLES / "scaled_counter.json")
        self.assertEqual(synthesize(loop, mode="fixed").status, "UNKNOWN")
        result = synthesize(loop, mode="updates")
        self.assertEqual(result.status, "PROVED")
        self.assertGreater(result.candidate_counts["updates"], 0)

    def test_guard_recovers_transformed_boundary(self):
        loop = load_loop(EXAMPLES / "sheared_counter.json")
        self.assertEqual(synthesize(loop, mode="updates").status, "UNKNOWN")
        result = synthesize(loop)
        self.assertEqual(result.status, "PROVED")
        self.assertIn(Predicate((1, -1, -1), 0), result.invariant)
        self.assertGreater(result.candidate_counts["guard"], 0)

    def test_change_of_variables_preserves_all_four_formulas(self):
        original = load_loop(EXAMPLES / "scaled_counter.json")
        sheared = load_loop(EXAMPLES / "sheared_counter.json")
        z, y, n = sheared.state
        zp, yp, np = sheared.next_state
        replace = tuple(zip(original.state + original.next_state, (z - y, y, n, zp - yp, yp, np)))
        fields = ("precondition", "guard", "transition", "postcondition")
        for field in fields:
            with self.subTest(formula=field):
                translated = z3.substitute(getattr(original, field), *replace)
                solver = z3.Solver()
                solver.add(z3.Xor(translated, getattr(sheared, field)))
                self.assertEqual(solver.check(), z3.unsat)

    def test_wrong_assertion_is_not_proved(self):
        loop = load_loop(EXAMPLES / "wrong_assertion.json")
        result = synthesize(loop)
        self.assertEqual(result.status, "UNKNOWN")
        self.assertEqual(result.reason, "candidate space exhausted")
        self.assertEqual(result.checks, {})

    def test_common_equality_across_two_updates(self):
        loop = load_loop(EXAMPLES / "branching_counter.json")
        self.assertEqual(loop.deltas, ((2, 6, 0), (1, 3, 0)))
        result = synthesize(loop)
        self.assertEqual(result.status, "PROVED")
        self.assertIn(Predicate((3, -1, 0), 0, equality=True), result.invariant)

    def test_entry_range_can_widen_guard_bound(self):
        loop = load_spec(pre="x == 10 and n == 0", post="x <= 10")
        boundary = Predicate((1, -1), 10)
        self.assertIn(boundary, guard_predicates(loop, Budget(2000)))
        checks = obligations(loop, (boundary,))
        solver = z3.Solver()
        solver.add(checks["initialization"])
        self.assertEqual(solver.check(), z3.unsat)

    def test_branch_bound_covers_the_entry_for_affine_assignments(self):
        loop = load_spec(pre="x == 10 and n == 0", branches=[{"updates": {"x": "n"}}])
        self.assertIsNone(loop.deltas)
        self.assertEqual(branch_guard_predicates(loop, Budget(2000)),
                         [Predicate((1, -1), 10)])

    def test_branch_bound_skips_unbounded_successors(self):
        loop = load_spec(branches=[{"updates": {"x": "2*x"}}])
        self.assertEqual(branch_guard_predicates(loop, Budget(2000)), [])

    def test_branch_refinement_timeout_leaves_coarse_candidates_available(self):
        loop = load_loop(EXAMPLES / "sheared_counter.json")
        check = Budget.check

        def stop_refinement(budget, solver, phase, *, deadline=None):
            if deadline is not None:
                raise SearchStopped("mock refinement timeout")
            return check(budget, solver, phase)

        with patch.object(Budget, "check", stop_refinement):
            result = synthesize(loop, mode="guard-branch")
        self.assertEqual(result.status, "PROVED")
        self.assertEqual(result.candidate_counts["guard-branch"], 0)

    def test_general_affine_transition_can_use_fixed_candidates(self):
        loop = load_spec(branches=[{"updates": {"x": "2*x + 1"}}], post="x >= n")
        self.assertIsNone(loop.deltas)
        result = synthesize(loop)
        self.assertEqual(result.status, "PROVED")
        self.assertEqual(result.invariant, ())
        self.assertEqual(result.candidate_counts["updates"], 0)
        self.assertEqual(result.candidate_counts["guard"], 0)

    def test_updates_read_old_values(self):
        loop = load_spec(branches=[{"updates": {"x": "n", "n": "x"}}])
        x, n = loop.state
        after_x, after_n = loop.next_state
        solver = z3.Solver()
        solver.add(loop.transition, x == 1, n == 2, z3.Or(after_x != 2, after_n != 1))
        self.assertEqual(solver.check(), z3.unsat)

    def test_direct_enumeration_and_round_limit(self):
        loop = load_spec(post="x >= n")
        result = synthesize(loop, search="enumerate", max_rounds=1)
        self.assertEqual(result.status, "PROVED")
        self.assertEqual(result.queries["selection"], 0)
        example = load_loop(EXAMPLES / "scaled_counter.json")
        limited = synthesize(example, max_rounds=1)
        self.assertEqual(limited.status, "UNKNOWN")
        self.assertEqual(limited.reason, "candidate round budget exhausted")

    def test_invalid_expression_is_rejected(self):
        for expression in ("x*x", "abs(x)"):
            with self.subTest(expression=expression):
                with self.assertRaisesRegex(ValueError, "affine integer expression"):
                    load_spec(branches=[{"updates": {"x": expression}}])

    def test_exported_queries_recheck_as_unsatisfiable(self):
        with tempfile.TemporaryDirectory() as directory:
            run = subprocess.run(
                [sys.executable, "-m", "loopinv", str(EXAMPLES / "sheared_counter.json"),
                 "--proof-dir", directory],
                cwd=ROOT, capture_output=True, text=True, check=True, timeout=15)
            result = json.loads(run.stdout)
            self.assertEqual(result["status"], "PROVED")
            self.assertEqual(set(result["proof_files"]), {"initialization", "preservation", "exit"})
            for path in result["proof_files"].values():
                with self.subTest(path=path):
                    solver = z3.Solver()
                    solver.from_file(path)
                    self.assertEqual(solver.check(), z3.unsat)


if __name__ == "__main__":
    unittest.main()
