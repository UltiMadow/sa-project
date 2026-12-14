import csv
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import z3

from loopinv import m41
from loopinv.challenge import verify_proof
from loopinv.ice import Counterexample, SearchStopped
from loopinv.m41_report import audit, summarize, validate_row
from loopinv.model import load_loop, read_spec
from loopinv.stages import LinearBudget, MIN_FEEDBACK, PROFILES
from loopinv.suites import FINAL, dump
from loopinv.synthesis import synthesize

SOURCE = Path(__file__).resolve().parents[1] / "examples/linear_counter.json"
EXIT = Counterexample("exit", (1,))
STEP = Counterexample("preservation", (0,), (1,))


class BudgetTests(unittest.TestCase):
    def setUp(self):
        self.t = 100.0
        for module in ("ice", "stages"):
            clock = patch(f"loopinv.{module}.monotonic", side_effect=lambda: self.t)
            clock.start()
            self.addCleanup(clock.stop)
        self.budget = LinearBudget(10000, PROFILES["staged"])

    def test_only_feedback_after_entering_linear_search_counts(self):
        self.budget.observe(EXIT)
        self.t += 1
        self.budget.begin(self.t)
        self.assertEqual(self.budget.inductive, 0)
        self.assertEqual(self.budget.remaining_ms(), 8000)
        with self.assertRaises(RuntimeError):
            self.budget.begin(self.t)

    def test_global_deadline_cannot_be_extended(self):
        self.t += 9
        self.budget.begin(self.t)
        solver = Mock()
        solver.check.return_value = z3.unsat
        self.budget.check(solver, "selection")
        solver.set.assert_called_once_with(timeout=1000)
        self.t += 1
        with self.assertRaises(SearchStopped):
            self.budget.before_selection()
        self.budget.stopped_reason("timeout")
        self.assertEqual(self.budget.stop, "global-limit")

    def test_first_gate_needs_an_inductive_candidate(self):
        self.budget.begin(self.t)
        for _ in range(MIN_FEEDBACK):
            self.budget.observe(STEP)
        self.t += 1
        with self.assertRaisesRegex(SearchStopped, "checkpoint 1"):
            self.budget.before_selection()
        self.assertEqual(self.budget.stop, "gate-1")

    def test_second_gate_and_no_restart(self):
        self.budget.begin(self.t)
        self.budget.observe(EXIT)
        for _ in range(MIN_FEEDBACK):
            self.budget.observe(STEP)
        self.t += 1
        self.budget.before_selection()
        self.budget.before_selection()
        self.assertEqual(len(self.budget.decisions), 1)
        self.t += 2
        with self.assertRaisesRegex(SearchStopped, "checkpoint 2"):
            self.budget.before_selection()
        self.assertEqual(self.budget.stop, "gate-2")

    def test_sparse_feedback_relaxes_only_one_level(self):
        self.budget.begin(self.t)
        self.t += 3.5
        with self.assertRaisesRegex(SearchStopped, "checkpoint 2"):
            self.budget.before_selection()
        self.assertEqual([d["required"] for d in self.budget.decisions], [0, 1])

    def test_both_gates_can_pass_but_hard_limit_still_applies(self):
        self.budget.begin(self.t)
        for _ in range(MIN_FEEDBACK):
            self.budget.observe(EXIT)
        self.t += 4
        self.budget.before_selection()
        self.assertEqual(len(self.budget.decisions), 2)
        self.assertEqual(self.budget.remaining_ms(), 4000)
        self.t += 4
        with self.assertRaises(SearchStopped):
            self.budget.remaining_ms()
        self.assertEqual(self.budget.stopped_reason("canceled"), "linear time budget exhausted")
        self.assertEqual(self.budget.stop, "linear-limit")


class IntegrationTests(unittest.TestCase):
    def test_only_the_staged_cap_changes_in_the_second_trial(self):
        self.assertEqual(m41.policies(8000), PROFILES)
        policies = m41.policies(10000)
        self.assertEqual(policies["staged"], (1000, 3000, 10000))
        self.assertEqual(policies["fixed"], PROFILES["fixed"])
        self.assertIsNone(policies["full"])
        for limit in (3000, 11000):
            with self.assertRaises(ValueError):
                m41.policies(limit)

    def test_invalid_limits_and_unrelated_mode_rejected(self):
        for limits in ((), (0,), (5, 10), (10, 10, 20), (10, 8, 20), (True,)):
            with self.subTest(limits=limits), self.assertRaises(ValueError):
                LinearBudget(10000, limits)
        with self.assertRaisesRegex(ValueError, "adaptive-linear"):
            synthesize(load_loop(SOURCE), mode="adaptive", linear_limits_ms=(100,))

    def test_default_and_staged_proofs_are_checkable(self):
        loop = load_loop(SOURCE)
        for profile, limits in PROFILES.items():
            r = synthesize(loop, mode="adaptive-linear", linear_limits_ms=limits)
            self.assertEqual(r.status, "PROVED")
            self.assertEqual(len(verify_proof(loop, r.linear["learned"])), 3)
            self.assertEqual(r.schedule is None, profile == "full")
            if r.schedule:
                self.assertTrue(r.schedule["entered"])
                self.assertFalse(r.schedule["stop"])

    def test_linear_expiration_never_exports_unchecked_invariant(self):
        original = LinearBudget.begin
        with patch.object(LinearBudget, "begin", lambda self, start: original(self, start - 1)):
            r = synthesize(load_loop(SOURCE), mode="adaptive-linear", linear_limits_ms=(1,))
        self.assertEqual(r.status, "UNKNOWN")
        self.assertEqual(r.schedule["stop"], "linear-limit")
        self.assertFalse(r.checks)
        self.assertIsNone(r.invariant)
        self.assertEqual(r.linear["learned"], "")

    def test_cli_and_no_linear_entry(self):
        result = subprocess.run([sys.executable, "-m", "loopinv", str(SOURCE), "--mode",
                                 "adaptive-linear", "--linear-budget", "staged", "--max-linear", "0"],
                                check=True, text=True, capture_output=True)
        data = json.loads(result.stdout)
        self.assertFalse(data["schedule"]["entered"])
        self.assertEqual(data["schedule"]["decisions"], [])
        self.assertEqual(data["schedule"]["limits_ms"], list(PROFILES["staged"]))

    def test_replay_rejects_missing_proofs_and_invalid_gate(self):
        self.assertFalse(set(m41.MANIFESTS).intersection(FINAL))
        item = m41.Input("b2-dev", "linear_counter", "", "valid", read_spec(SOURCE))
        rows = [m41.evaluate((item, p)) for p in PROFILES]
        with tempfile.TemporaryDirectory() as folder, patch(
                "loopinv.m41_report.development_inputs", return_value=[item]):
            root = Path(folder)
            path = root / "results.csv"
            with path.open("w", newline="", encoding="utf-8") as f:
                writer = csv.DictWriter(f, fieldnames=rows[0])
                writer.writeheader()
                writer.writerows(rows)
            dump(root / "config.json", dict(**m41.settings(), workers=1, csv_sha256=m41.digest(path)))
            groups, counts = audit(root)
            self.assertEqual(counts["proof_queries"], 9)
            report = summarize(groups, 1)
            self.assertIn("full → staged", report)
            self.assertIn("| LaM4Inv（开发子集） | full |", report)
            self.assertNotIn("| b2-dev |", report)
            path.write_text("bad", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "mismatch"):
                audit(root)
        with self.assertRaisesRegex(ValueError, "proof status"):
            validate_row(dict(rows[0], invariant=""))
        with self.assertRaisesRegex(ValueError, "disagrees"):
            validate_row(dict(rows[-1], status="UNKNOWN", invariant="", stop="gate-1"))


if __name__ == "__main__":
    unittest.main()
