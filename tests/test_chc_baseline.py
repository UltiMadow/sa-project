"""Checks for the development-only baseline protocol. No cache or baseline binary needed."""

import json
from pathlib import Path
from subprocess import CompletedProcess, TimeoutExpired
import unittest
from unittest.mock import patch

from evaluation import chc_baseline as runner
from evaluation import chc_report as report


def sample(method, status="PROVED"):
    row = dict.fromkeys(runner.FIELDS, "")
    row.update(sha256="abc", method=method, status=status, elapsed_ms="150.5")
    if status == "TIMEOUT":
        row["elapsed_ms"] = "10000"
    if status in report.DECISIONS:
        if method in ("quadratic", "ice-dt"):
            row.update(evidence="rule-model", certificate="x0 == 0", import_ms="10")
        else:
            row.update(evidence="golem-validated" if method == "golem" else "native-answer",
                       reason="sat" if status == "PROVED" else "unsat")
    return row


def matrix():
    return [sample(m) for m in runner.METHODS]


class RunnerTests(unittest.TestCase):
    def test_rotating_order_and_complete_pairs(self):
        inputs = [(str(i), b"same input") for i in reversed(range(7))]
        tasks = list(runner.jobs(inputs))
        self.assertEqual(len(tasks), len(inputs)*4)
        self.assertEqual([m for h, _, m in tasks if h == "0"], list(runner.METHODS))
        for digest, data in inputs:
            self.assertCountEqual([m for h, d, m in tasks if h == digest and d == data], runner.METHODS)
        self.assertEqual(list(runner.jobs(reversed(inputs))), tasks)

    def test_native_direction_and_validation(self):
        for token, status in (("sat", "PROVED"), ("unsat", "VIOLATED")):
            self.assertEqual(runner.native("spacer", token)["status"], status)
            validated = token + "\nInternal witness validation successful!"
            self.assertEqual(runner.native("golem", validated)["status"], status)
            self.assertEqual(runner.native("golem", token)["status"], "ERROR")
        for invalid in ("", "sat\nunsat", "error\nsat", "unknown\nsat"):
            self.assertEqual(runner.native("spacer", invalid)["status"], "ERROR")
        self.assertEqual(runner.native("golem", "unknown")["status"], "UNKNOWN")

    def test_same_envelope_no_label_or_digest_in_arguments(self):
        for method in runner.METHODS:
            command = runner.command(method, Path("/code"), Path("input.smt2"), "/z3", "/golem")
            self.assertEqual(command[:4], ["prlimit", "--core=0", "--as=1073741824", "--"])
            self.assertEqual(command[-1], Path("input.smt2"))
            self.assertNotIn("expected_verdict", str(command))
        with self.assertRaises(ValueError):
            runner.command("bad", Path("."), Path("x"), "z3", "golem")

    def test_watchdog_preserves_completed_import_only(self):
        timeout = TimeoutExpired("test", 10, output=b'{"import_ms": 242.5}\n{"status": "PROVED"')
        with patch.object(runner.subprocess, "run", side_effect=timeout) as execute:
            row = runner.measure([], "ice-dt", Path("."))
        self.assertEqual(execute.call_args.kwargs["timeout"], 10)
        self.assertEqual((row["status"], row["elapsed_ms"], row["import_ms"]), ("TIMEOUT", 10000, 242.5))
        self.assertNotIn("certificate", row)

    def test_late_answer_does_not_count(self):
        with patch.object(runner, "monotonic", side_effect=[1, 11.01]), \
                patch.object(runner.subprocess, "run", return_value=CompletedProcess([], 0, b"sat", b"")):
            result = runner.measure([], "spacer", Path("."))
        self.assertEqual(result["status"], "TIMEOUT")

    def test_crash_is_not_unknown_or_proof(self):
        with patch.object(runner.subprocess, "run", return_value=CompletedProcess([], -11, b"sat", b"")):
            row = runner.measure([], "spacer", Path("."))
        self.assertEqual(row["status"], "ERROR")
        self.assertIn("-11", row["reason"])

    def test_recorded_worker_model(self):
        result = dict(status="PROVED", certificate="x0 >= 0", evidence="rule-model")
        data = ('{"import_ms": 2.4}\n' + json.dumps(result) + "\n").encode()
        with patch.object(runner.subprocess, "run", return_value=CompletedProcess([], 0, data, b"")):
            row = runner.measure([], "quadratic", Path("."))
        self.assertEqual(row["import_ms"], 2.4)
        self.assertEqual(row["certificate"], result["certificate"])


class AuditTests(unittest.TestCase):
    def test_reference_levels(self):
        self.assertEqual(report.label(b"- expected_verdict: true\n  majority_vote_verdict: sat_validated"),
                         "sat_validated")
        self.assertEqual(report.label(b"- expected_verdict: false\n  majority_vote_verdict: unsat"), "unsat")
        self.assertEqual(report.label(b"  expected_verdict: true  # placeholder verdict"), "placeholder")
        self.assertEqual(report.label(b"- expected_verdict: true"), "expected_true")
        for malformed in (b"", b"- expected_verdict: true\n  majority_vote_verdict: unsat",
                          b"- expected_verdict: true\n  majority_vote_verdict: other"):
            with self.assertRaises(ValueError):
                report.label(malformed)

    def test_complete_matrix_and_conflicts(self):
        group = report.check_matrix({"abc"}, matrix())["abc"]
        self.assertFalse(report.conflicts(group, "sat"))
        self.assertFalse(report.conflicts(group, "placeholder"))
        self.assertTrue(report.conflicts(group, "unsat"))
        group["golem"] = sample("golem", "VIOLATED")
        self.assertTrue(report.conflicts(group, "placeholder"))

    def test_reject_incomplete_duplicate_or_unexpected_rows(self):
        for rows in (matrix()[:-1], matrix()*2, [*matrix(), sample("other")]):
            with self.assertRaises(ValueError):
                report.check_matrix({"abc"}, rows)
        with self.assertRaises(ValueError):
            report.check_matrix({"def"}, matrix())

    def test_reject_inconsistent_evidence_and_overruns(self):
        for method, changes in (
            ("ice-dt", {"status": "VIOLATED"}), ("quadratic", {"certificate": ""}),
            ("quadratic", {"status": "UNKNOWN"}), ("golem", {"evidence": "native-answer"}),
            ("spacer", {"reason": "unsat"}), ("spacer", {"elapsed_ms": "10001"}),
            ("spacer", {"elapsed_ms": "nan"}), ("ice-dt", {"import_ms": "999"}),
            ("golem", {"status": "TIMEOUT", "elapsed_ms": "1"}),
        ):
            rows = matrix()
            rows[runner.METHODS.index(method)].update(changes)
            with self.subTest(method=method, changes=changes), self.assertRaises(ValueError):
                report.check_matrix({"abc"}, rows)

    def test_time_and_penalty_use_different_denominators(self):
        rows = [sample("spacer", status) for status in ("PROVED", "TIMEOUT", "ERROR")]
        stats = report.measure(rows)
        self.assertEqual(stats["median"], 150.5)
        self.assertAlmostEqual(stats["mean"], (301+10000)/3)
        self.assertAlmostEqual(stats["par2"], (150.5+40000)/3)
        self.assertIsNone(report.measure(rows[1:])["median"])

    def test_macro_average_is_equal_weight_by_group(self):
        meta = {"a": {"group": "1"}, "b": {"group": "1"}, "c": {"group": "2"}}
        table = {h: {"spacer": sample("spacer", "UNKNOWN" if h == "c" else "PROVED")} for h in meta}
        self.assertEqual(report.macro(meta, table, "spacer", "group"), 0.5)

    def test_report_uses_all_inputs(self):
        meta = {"abc": dict(group="g", source="sample")}
        config = dict(workers=14, cpus=16, commit=runner.COMMIT, z3="4", golem="test", ice_dt_rounds=128)
        table = report.check_matrix(meta, matrix())
        text = report.report(config, meta, table, {"abc": "sat_validated"})
        self.assertIn("100.00%", text)
        self.assertIn("共同判定 1 项", text)
        with self.assertRaises(ValueError):
            report.report(config, meta, table, {})


class DiagnosticsTests(unittest.TestCase):
    def test_sensitivity_runs_only_process_failures(self):
        from evaluation.chc_diagnostics import check, selected
        rows = matrix()
        rows[0] = sample("quadratic", "ERROR")
        rows[1] = sample("spacer", "TIMEOUT")
        table = report.check_matrix({"abc"}, rows)
        self.assertEqual(selected(table), [("abc", "quadratic")])
        retries = [dict(rows[0], limit_gib=str(limit)) for limit in (1, 4)]
        check(table, retries)
        for bad in (retries[:1], retries * 2, [dict(retries[0], method="spacer")]):
            with self.assertRaises(ValueError):
                check(table, bad)

    def test_replay_calls_original_rule_checker(self):
        from loopinv import chc

        raw = Path("examples/multi_phase_safe.smt2").read_bytes()
        package = Path(chc.__file__).parent
        row = sample("ice-dt")
        row["certificate"] = "pc == x0"
        self.assertEqual(report.replay_one(("abc", raw, [row]), package=package), 1)
        row["certificate"] = "pc == 0"
        with self.assertRaisesRegex(ValueError, "certificate replay"):
            report.replay_one(("abc", raw, [row]), package=package)


if __name__ == "__main__":
    unittest.main()
