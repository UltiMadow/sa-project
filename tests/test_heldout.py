import unittest
from collections import Counter
from unittest.mock import patch

from evaluation import heldout as run, heldout_report as report
from loopinv.model import parse_loop


SPEC = dict(variables=["x"], pre="x == 0", guard="x < 3",
            branches=[dict(updates={"x": "x + 1"})], post="x == 3")


class HeldoutTests(unittest.TestCase):
    def test_inputs_and_budgets(self):
        cases, checks = run.inputs()
        self.assertEqual(Counter(c["suite"] for c in cases), {
            "aeval": 36, "synthetic": 25, "extended-test": 45, "holdout": 165})
        self.assertEqual(len(checks), 168)
        self.assertEqual(sum(len(c["checks"]) for c in checks), 684)
        self.assertFalse(any("expected" in c for c in cases))
        protocol = run.settings(cases)
        self.assertEqual(tuple(protocol["profiles"]), run.METHODS)
        self.assertEqual((protocol["timeout_ms"], protocol["ice_ms"]), (10000, 2000))
        self.assertEqual(protocol["options"]["max_rounds"], 128)
        self.assertEqual(protocol["profiles"]["ice-dt"]["max_rounds"], 128)

    def test_changed_manifest_rejected(self):
        with patch.dict(run.MANIFESTS, {"aeval/manifest.json": "wrong"}):
            with self.assertRaisesRegex(ValueError, "changed test manifest"):
                run.inputs()

    def test_late_result_withheld_and_no_label_in_job(self):
        item = dict(suite="private", name="label", spec=SPEC, coefficient="3", expected="PROVED")
        answer = dict(elapsed_ms=10000.001, status="PROVED", invariant="x <= 3", reason="ok")
        with patch("evaluation.history_run.isolate", return_value=answer) as submit:
            r = run.evaluate((item, "spacer"), package="folder")
        self.assertEqual(submit.call_args.args[1], dict(method="spacer", spec=SPEC, package="folder"))
        self.assertEqual((r["status"], r["invariant"], r["trace"]), ("UNKNOWN", "", ""))
        self.assertTrue(report.timeout(r))

    def test_baseline_verdict_and_budget_checked(self):
        loop = parse_loop(SPEC)
        row = dict(method="ice-dt", status="PROVED", trace="", invariant="x <= 3",
                   rounds="129", queries="11", reason="ok", elapsed_ms="100", details="{}")
        with self.assertRaisesRegex(ValueError, "invalid ICE-DT budget"):
            report.validate(loop, row, "PROVED", Counter())
        report.validate(loop, row, "PROVED", Counter(), time_only=True)
        with self.assertRaisesRegex(ValueError, "contradiction"):
            report.validate(loop, row, "VIOLATED", Counter(), time_only=True)
        with self.assertRaises(ValueError):
            report.validate(loop, dict(row, rounds="5", invariant="x == 0"), "PROVED", Counter())

    def test_original_conditioned_retention(self):
        def entry(name, k, proved):
            return dict(case=name, suite="holdout", coefficient=k,
                        quadratic=dict(status="PROVED" if proved else "UNKNOWN"))
        groups = [entry("a", "", True), entry("a", "-1", False), entry("a", "1", True),
                  entry("b", "", False), entry("b", "1", True)]
        self.assertEqual(report.retention(groups, "quadratic"),
                         dict(original=1, variants=2, retained=1, eligible=2))

    def test_quadratic_evidence_and_trace(self):
        for spec, status in ((SPEC, "PROVED"), (dict(SPEC, post="x == 0"), "VIOLATED")):
            item = dict(suite="local", name="tiny", spec=spec, coefficient="")
            with patch("evaluation.history_run.isolate", return_value=run.solve(spec, "quadratic")):
                row = run.evaluate((item, "quadratic"), package="folder")
            self.assertEqual(row["status"], status)
            report.validate(parse_loop(spec), row, status, Counter())
            field = "trace" if status == "VIOLATED" else "invariant"
            with self.assertRaises(ValueError):
                report.validate(parse_loop(spec), dict(row, **{field: ""}), status, Counter())
