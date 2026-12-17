"""The stability cohort must remain independent of new outcomes."""

from unittest import TestCase

from evaluation import chc_stability_report as report
from evaluation.chc_stability_report import ARCH, D, E, prev


class StabilityReportTests(TestCase):
    def test_historical_target_and_dynamic_retests(self):
        proved = dict(status="PROVED")
        missed = dict(status="TIMEOUT")
        unsafe = dict(status="VIOLATED")
        old = {prev.B: dict(a=proved, b=missed, c=unsafe), D: dict(a=missed, b=proved, c=unsafe)}
        focus = report.targets(old)
        self.assertEqual(focus, {"a"})
        new = {ARCH: old[D], D: dict(a=proved, b=missed, c=unsafe, d=missed),
               E: dict(a=proved, b=missed, c=missed, d=proved)}
        self.assertEqual(report.subset(new, focus), {"a","b","c","d"})

    def test_missing_repeat_is_not_an_unsolved_case(self):
        row = dict(status="TIMEOUT")
        results = {m: {"h": row} for m in (ARCH, D, E)}
        with self.assertRaisesRegex(ValueError, "missing"):
            report.validate(results, {"h"}, [])

    def test_archived_comparison(self):
        report.audit(report.PILOT)
        report.audit(report.run.ARCHIVE)
