import csv
import json
import random
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from loopinv import m41, m42
from loopinv.challenge import verify_proof
from loopinv.ice import Budget, Counterexample, Predicate
from loopinv.linear import LinearIceSearch
from loopinv.m42_report import audit, summarize, validate, verify_base
from loopinv.model import parse_loop, read_spec
from loopinv.stages import LinearBudget
from loopinv.strengthen import StrengtheningSearch, choose_helpers
from loopinv.suites import FINAL, dump
from loopinv.synthesis import synthesize

MODE = "adaptive-linear"
# The two moves keep a+j >= 1. This fact alone admits bad exits if j overshoots m+1.
SOURCE = Path(__file__).resolve().parents[1] / "examples/inductive_strengthening.json"
SPEC = read_spec(SOURCE)


class MaskTests(unittest.TestCase):
    def test_masks_agree_with_exhaustive_conjunctions(self):
        rng = random.Random(42)
        budget = Budget(10000)
        for _ in range(500):
            size = 1 << rng.randrange(1, 7)
            pos = [rng.randrange(size) for _ in range(rng.randrange(3))]
            neg = [rng.randrange(size) for _ in range(rng.randrange(1, 4))]
            edges = [(rng.randrange(size), rng.randrange(size)) for _ in range(rng.randrange(6))]
            solutions = {s for s in range(size) if not any(p & s for p in pos)
                         and all(n & s for n in neg) and all(p & s or not q & s for p, q in edges)}
            result = choose_helpers(size - 1, pos, neg, edges, budget)
            if solutions:
                self.assertIn(result, solutions)
            else:
                self.assertIsNone(result)

    def test_implication_closure_and_repair(self):
        budget = Budget(1000)
        edges = [(2, 4), (1, 2)]
        self.assertIsNone(choose_helpers(7, [1], [4], edges, budget))
        self.assertEqual(choose_helpers(7, [], [4], edges, budget), 7)

    def test_whole_conjunction_and_replay_on_fallback(self):
        loop = parse_loop(SPEC)
        x = Predicate((-1, -1, 0, 0), -1)
        y = Predicate((0, 0, -1, 0), 0)
        helper = Predicate((0, 1, -1, 0), 1)
        search = StrengtheningSearch([helper], (), (), 3, loop, 2, 32)
        search.started = 0.0
        search.last = (x, y)
        search.refine(Counterexample("preservation", (0, 1, 1, 0), (1, 2, 1, 0)))
        self.assertFalse(search.base)
        search.refine(Counterexample("exit", (-1, 2, 0, 0)))
        self.assertEqual(search.select(Budget(1000)), (x, y, helper))
        search.refine(Counterexample("initialization", (0, 1, 1, 0)))
        with patch("loopinv.strengthen.MAX_PER_ATTEMPT", 1), patch.object(
                LinearIceSearch, "select", return_value=()) as resumed:
            self.assertEqual(search.select(Budget(1000)), ())
            resumed.assert_called_once()
        self.assertEqual(search.capped, 1)
        self.assertEqual(len(search.history), 3)
        self.assertFalse(search.base)

    def test_impossible_pool_falls_back_without_spending_a_round(self):
        loop = parse_loop(SPEC)
        # The only pool predicate accepts the exit counterexample too.
        search = StrengtheningSearch([Predicate((0, 0, 0, 1), 0)], (), (), 3, loop, 2, 32)
        search.started = 0.0
        search.last = (Predicate((-1, -1, 0, 0), -1),)
        search.refine(Counterexample("exit", (0, 1, -1, 0)))
        with patch.object(LinearIceSearch, "select", return_value=None):
            self.assertIsNone(search.select(Budget(1000)))
        self.assertEqual((search.exhausted, search.extra_rounds), (1, 0))
        self.assertFalse(search.base)

    def test_total_cap_prevents_restart_after_another_exit(self):
        loop = parse_loop(SPEC)
        helper = Predicate((0, 1, -1, 0), 1)
        search = StrengtheningSearch([helper], (), (), 3, loop, 2, 32)
        search.started = 0.0
        search.last = (Predicate((-1, -1, 0, 0), -1),)
        with patch("loopinv.strengthen.MAX_EXTRA_ROUNDS", 0):
            search.refine(Counterexample("exit", (0, 1, -1, 0)))
        self.assertFalse(search.base)
        self.assertEqual(search.attempts, 0)
        self.assertEqual(len(search.history), 1)


class StrengtheningTests(unittest.TestCase):
    def test_per_fit_counts_the_base_once_but_keeps_all_feedback(self):
        budget = LinearBudget(10000, (1000, 3000, 10000))
        budget.begin(budget.started)
        example = Counterexample("exit", (1,))
        budget.observe(example)
        budget.observe(example, continued=True)
        budget.observe(Counterexample("preservation", (1,), (2,)), continued=True)
        self.assertEqual((budget.inductive, budget.feedback), (1, 3))
        budget.observe(example)
        self.assertEqual((budget.inductive, budget.feedback), (2, 4))
        loop = parse_loop(SPEC)
        for options in (dict(strengthen=True), dict(linear_limits_ms=(1, 2, 3))):
            with self.assertRaisesRegex(ValueError, "staged"):
                synthesize(loop, mode=MODE, progress_per_fit=True, **options)

    def test_cli_reuses_inductive_conjunction(self):
        result = subprocess.run([sys.executable, "-m", "loopinv", str(SOURCE), "--mode", MODE,
                                 "--strengthen", "--linear-limits-ms", "1000", "3000", "10000"],
                                check=True, capture_output=True, text=True)
        data = json.loads(result.stdout)
        self.assertEqual(data["status"], "PROVED")
        base = data["linear"]["strengthened_from"]
        self.assertTrue(base)
        self.assertTrue(data["schedule"]["entered"])
        self.assertGreater(data["linear"]["extra_rounds"], 0)
        verify_base(parse_loop(SPEC), base)
        verify_proof(parse_loop(SPEC), " and ".join(data["invariant"]))

    def test_no_partial_certificate_on_failure(self):
        loop = parse_loop(SPEC)
        with self.assertRaisesRegex(ValueError, "adaptive-linear"):
            synthesize(loop, strengthen=True)
        r = synthesize(loop, mode=MODE, strengthen=True, max_linear=0)
        self.assertEqual(r.linear["attempts"], 0)
        self.assertEqual(r.status, "UNKNOWN")
        unsafe = parse_loop(dict(SPEC, post="a+m > 0"))
        r = synthesize(unsafe, mode=MODE, strengthen=True)
        self.assertEqual(r.status, "UNKNOWN")
        self.assertEqual(r.linear["strengthened_from"], "")
        self.assertFalse(r.checks)
        self.assertIsNone(r.invariant)

    def test_no_linear_entry_and_unchanged_defaults(self):
        loop = parse_loop(dict(SPEC, post="j >= 1"))
        regular = synthesize(loop, mode=MODE)
        enabled = synthesize(loop, mode=MODE, strengthen=True)
        self.assertEqual(regular.status, enabled.status)
        self.assertNotIn("attempts", regular.linear)
        self.assertEqual(enabled.linear["attempts"], 0)
        self.assertEqual(enabled.linear["linear_rounds"], 0)

    def test_round_budget_does_not_restart_on_strengthening(self):
        loop = parse_loop(SPEC)

        # Force a known inductive candidate on the very last round. Z3 can
        # otherwise take different numbers of rounds in different contexts.
        def fit(search, budget):
            search.started = budget.started
            budget.begin(search.started)
            search.linear_rounds = 1
            return (Predicate((-1, -1, 0, 0), -1),)

        with patch.object(LinearIceSearch, "select", fit):
            r = synthesize(loop, mode=MODE, strengthen=True, max_rounds=1,
                           linear_limits_ms=(1000, 3000, 10000), progress_per_fit=True)
        self.assertEqual(r.linear["attempts"], 1)
        self.assertEqual(r.schedule["inductive"], 1)
        self.assertEqual(r.status, "UNKNOWN")
        self.assertEqual(r.reason, "candidate round budget exhausted")
        self.assertEqual(r.linear["strengthened_from"], "")
        self.assertFalse(r.checks)

    def test_audit_checks_inductiveness_and_gate_pairing(self):
        loop = parse_loop(SPEC)
        with self.assertRaisesRegex(ValueError, "starting point"):
            verify_base(loop, "a == 0")
        with self.assertRaisesRegex(ValueError, "starting point"):
            verify_base(loop, "a+j >= 1 and j-m <= 1")
        self.assertFalse(set(m41.MANIFESTS).intersection(FINAL))
        item = m41.Input("b2-dev", "easy", "", "valid", dict(SPEC, post="j >= 1"))
        rows = [m42.evaluate((item, p)) for p in m42.PROFILES]
        with tempfile.TemporaryDirectory() as folder, patch(
                "loopinv.m41_report.development_inputs", return_value=[item]):
            path = Path(folder) / "results.csv"
            with path.open("w", newline="", encoding="utf-8") as f:
                writer = csv.DictWriter(f, fieldnames=rows[0])
                writer.writeheader()
                writer.writerows(rows)
            dump(path.parent / "config.json", dict(**m42.settings(), workers=1, csv_sha256=m41.digest(path)))
            paired, counts = audit(path.parent)
            self.assertEqual(counts["proof_queries"], 12)
            report = summarize(paired, 1)
            self.assertIn("staged → staged+A", report)
            self.assertIn("| LaM4Inv（开发子集） | staged+A |", report)
            self.assertNotIn("| b2-dev |", report)
            self.assertEqual(m42.experiment(path.parent)[1], set())
            bad = dict(paired[("b2-dev", "easy", "")]["staged+A"], extra_rounds=1)
            with self.assertRaisesRegex(ValueError, "counters"):
                validate(loop, bad, {})


if __name__ == "__main__":
    unittest.main()
