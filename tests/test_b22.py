import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import z3

from loopinv import golem, ice_dt
from loopinv.b22 import SENSITIVITY
from loopinv.b22_report import ALL, check_rows, summarize
from loopinv.challenge import verify_proof
from loopinv.ice import Budget, Counterexample, SearchStopped
from loopinv.model import parse_loop
from loopinv.suites import case_for

SPEC = dict(variables=["x"], pre="x == 0", guard="x < 3",
            branches=[{"updates": {"x": "x+1"}}], post="x == 3")
MODEL = "(define-fun Inv ((|x#0| Int)) Bool (<= |x#0| 3))"
VALIDATED = "Internal witness validation successful!"


class GolemTests(unittest.TestCase):
    def test_horn_matches_loop_with_explicit_exit_and_branches(self):
        loop = parse_loop(dict(SPEC, exit="x >= 1", branches=[
            {"when": "x < 1", "updates": {"x": "x+1"}},
            {"when": "x >= 1", "updates": {"x": "x+2"}}]))
        clauses = z3.parse_smt2_string(golem.horn(loop))
        self.assertEqual(len(clauses), 3)
        inv = z3.Function("Inv", z3.IntSort(), z3.BoolSort())
        x, y = loop.state[0], loop.next_state[0]
        expected = [z3.Implies(x == 0, inv(x)),
                    z3.Implies(z3.And(inv(x), x < 3,
                                      z3.Or(z3.And(x < 1, y == x+1),
                                            z3.And(x >= 1, y == x+2))), inv(y)),
                    z3.Not(z3.And(inv(x), x >= 1, x != 3))]
        for clause, variables, formula in zip(clauses, [(x,), (y, x), (x,)], expected):
            solver = z3.Solver()
            solver.add(z3.Xor(z3.substitute_vars(clause.body(), *variables), formula))
            self.assertEqual(solver.check(), z3.unsat)

    def test_polarity_validation_and_model_replay(self):
        proved = golem.parse_answer(f"sat\n(\n{MODEL}\n)\n{VALIDATED}\n")
        self.assertEqual(proved, ("PROVED", "validated CHC model", MODEL))
        self.assertEqual(golem.parse_answer(f"unsat\ntrace\n{VALIDATED}")[0], "VIOLATED")
        self.assertEqual(golem.parse_answer("unknown\n")[0], "UNKNOWN")
        for invalid in ("", "sat", "unsat", "sat\n" + VALIDATED, "unsat\nvalidation failed"):
            self.assertEqual(golem.parse_answer(invalid)[0], "ERROR")
        loop = parse_loop(SPEC)
        self.assertEqual(len(verify_proof(loop, golem.read_model(loop, MODEL))), 3)
        with self.assertRaisesRegex(ValueError, "preservation"):
            verify_proof(loop, golem.read_model(loop, MODEL.replace(" 3)", " 2)")))

    def test_timeout_and_process_error_are_different(self):
        loop = parse_loop(SPEC)
        with patch("loopinv.golem.subprocess.run", side_effect=subprocess.TimeoutExpired("golem", 1)):
            self.assertTrue(golem.solve(loop, Path("golem"), "test", None, 1000).timed_out)
        with patch("loopinv.golem.subprocess.run", return_value=subprocess.CompletedProcess(
                ["golem"], 1, "sat", "bad input")):
            self.assertEqual(golem.solve(loop, Path("golem"), "test", None, 1000).status, "ERROR")

    def test_reject_modified_release(self):
        with tempfile.TemporaryDirectory() as directory:
            archive = Path(directory) / "package"
            archive.write_bytes(b"not an official release")
            with self.assertRaisesRegex(ValueError, "SHA-256"):
                golem.install(Path(directory) / "golem", archive)

    @unittest.skipUnless(golem.BINARY.is_file(), "run make golem-setup for binary integration")
    def test_real_golem_on_safe_and_failing_inputs(self):
        golem.check_binary(golem.BINARY)
        for post, expected in (("x == 3", "PROVED"), ("x < 3", "VIOLATED")):
            loop = parse_loop(dict(SPEC, post=post))
            run = golem.solve(loop, golem.BINARY, "test", None, 3000)
            self.assertEqual(run.status, expected, run.reason)
            if run.invariant:
                verify_proof(loop, golem.read_model(loop, run.invariant))


class DecisionTreeTests(unittest.TestCase):
    def test_propagate_both_ways_and_detect_contradictions(self):
        samples = [Counterexample("initialization", (0,)), Counterexample("exit", (5,))]
        samples += [Counterexample("preservation", (a,), (b,)) for a, b in ((0, 1), (1, 2), (4, 5))]
        learner = ice_dt.Learner(1, samples, Budget(1000))
        self.assertTrue(learner.labels[2,])
        self.assertFalse(learner.labels[4,])
        with self.assertRaises(SearchStopped):
            learner.assign((1,), False)

    def test_penalty_is_directional(self):
        self.assertEqual(ice_dt.cut_cost(2, 2, 0, 2, 1, 0), 0)
        self.assertEqual(ice_dt.cut_cost(2, 2, 0, 2, 0, 1), 1)
        self.assertEqual(set(ice_dt.attributes(2)), {(1, 0), (0, 1), (1, 1), (1, -1)})

    def test_recursive_leaf_labels_respect_global_implications(self):
        samples = [Counterexample("initialization", (0,)), Counterexample("exit", (3,)),
                   Counterexample("initialization", (6,)), Counterexample("preservation", (1,), (5,)),
                   Counterexample("preservation", (5,), (2,))]
        learner = ice_dt.Learner(1, samples, Budget(1000))
        tree = learner.learn()
        def accepts(x):
            return z3.is_true(z3.simplify(ice_dt.encode(tree, (z3.IntVal(x),))))
        for (point,), value in learner.labels.items():
            self.assertEqual(accepts(point), value)
        self.assertTrue(accepts(0) and accepts(6) and not accepts(3))
        self.assertTrue(all(not accepts(x) or accepts(y) for (x,), (y,) in learner.edges))

    def test_bounded_examples_never_replace_full_verification(self):
        loop = parse_loop(dict(SPEC, pre="x == 100"))
        ex = ice_dt.teach(loop, False, Budget(1000))
        self.assertEqual(ex.state, (100,))
        self.assertEqual(ex.phase, "initialization")

    def test_certificate_and_round_limit(self):
        loop = parse_loop(SPEC)
        for rounds in (128, None):
            result = ice_dt.solve(loop, "test", None, 2000, rounds)
            self.assertEqual(result.status, "PROVED")
            self.assertEqual(len(verify_proof(loop, result.invariant)), 3)
        truncated = ice_dt.solve(loop, "test", None, 2000, 1)
        self.assertEqual(truncated.status, "UNKNOWN")
        self.assertFalse(truncated.timed_out)
        unsafe = parse_loop(dict(SPEC, guard="False", post="False"))
        self.assertEqual(ice_dt.solve(unsafe, "bad", None, 2000, 128).status, "UNKNOWN")


class ReportTests(unittest.TestCase):
    @patch("loopinv.b22_report.read_manifest", return_value=([1], [case_for("test", SPEC)]))
    def test_full_keys_conflicts_and_separate_extra_experiment(self, _):
        rows = {("test", "", m): dict(case="test", expected="unclassified", coefficient="",
                                      status="UNKNOWN", reason="no answer", elapsed_ms="100.0",
                                      rounds="3") for m in (*ALL, SENSITIVITY)}
        rows["test", "", "golem"].update(status="PROVED", invariant=MODEL)
        audit = check_rows(rows, [], True)
        self.assertEqual((audit["runs"], audit["extra_runs"], audit["proof_queries"]), (11, 1, 3))
        self.assertIn("轮数限制", summarize(rows, 1))
        rows["test", "", "spacer"]["status"] = "VIOLATED"
        with self.assertRaisesRegex(ValueError, "conflicting"):
            check_rows(rows, [], True)
        rows.pop(("test", "", "golem"))
        with self.assertRaisesRegex(ValueError, "missing"):
            check_rows(rows, [], True)


if __name__ == "__main__":
    unittest.main()
