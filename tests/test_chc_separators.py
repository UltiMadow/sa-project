"""Coverage and provenance for the paired development experiment."""

from unittest import TestCase

from evaluation import chc_separators_report as report
from evaluation.chc_separators_report import A, ARCH, B, E


class SeparatorReportTests(TestCase):
    def test_targets_include_baseline_drift_and_fresh_changes(self):
        decided = dict(status="PROVED", reason="unchanged")
        unknown = dict(status="TIMEOUT", reason="timeout")
        data = {m: dict(gain=unknown, drift=unknown, drop=decided, same=decided,
                        used=decided) for m in report.ALL}
        data[ARCH]["drift"] = decided
        data[B]["gain"] = decided
        data[B]["drop"] = unknown
        data[A]["used"] = dict(decided, reason=report.LOCAL)
        self.assertEqual(report.targets(data), {"gain", "drift", "drop", "used"})
        with self.assertRaisesRegex(ValueError, "incomplete"):
            report.validate(data, [])

    def test_proof_reason_is_specific_to_method_and_phase(self):
        for method, phase, reason in ((E, "location", report.LOCAL),
                                      (A, "pairs", report.COMPACT),
                                      (B, "location", report.COMPACT),
                                      (B, "pairs", report.LOCAL)):
            row = dict(method=method, reason=reason, phase=phase, status="PROVED")
            with self.assertRaisesRegex(ValueError, "invalid separator attribution"):
                report.check_rows({"h"},method,[row])

    def test_archived_results_reproduce(self):
        report.audit(report.run.ARCHIVE)
