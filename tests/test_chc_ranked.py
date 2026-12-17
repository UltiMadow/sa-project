"""Audit target membership, certificate ablations and paired regressions."""

from unittest import TestCase

from evaluation import chc_ranked_report as report
from evaluation.chc_ranked_report import ARCH, B, C, D, CONTROL


class ReportTests(TestCase):
    def test_split_retains_property_and_single_bounds(self):
        text = ("x9 == 1 and x2 == x3 and (not x1 == 1 or x2 >= 1) and "
                "(x2 <= 0 or x3 >= 2 or not x1 == 1) and (x4 <= 0 or x4 >= 2)")
        counts, variants = report.split(text)
        self.assertEqual(counts, dict(guarded="1", plain="1", equality="1"))
        for kind, reduced in variants.items():
            self.assertIn("x9 == 1", reduced)
            self.assertIn("x2 >= 1", reduced)
            self.assertEqual("x2 == x3" in reduced, kind != "equality")
            self.assertEqual("x4 >= 2" in reduced, kind != "plain")
            self.assertEqual("x3 >= 2" in reduced, kind != "guarded")

    def test_cohort_fixed_before_new_runs(self):
        p, t, v = dict(status="PROVED"), dict(status="TIMEOUT"), dict(status="VIOLATED")
        info = {k: dict(family="lustre/dragon", prior_gap="spacer") for k in "abcd"}
        info["d"]["prior_gap"] = ""
        data = {ARCH: dict(a=p,b=t,c=t,d=t), B: dict(a=t,b=v,c=t,d=t),
                C: dict(a=t,b=v,c=p,d=t), D: dict(a=p,b=t,c=t,d=p)}
        work = report.targets(info, data)
        self.assertEqual(work[CONTROL], {"b","c"})
        for method in report.TRIAL_METHODS:
            self.assertEqual(work[method], {"a","b","c"})

    def test_reject_misattributed_focus(self):
        for method,status,phase in ((B,"PROVED","pairs"),(C,"VIOLATED","pairs"),(D,"PROVED","ice")):
            row = dict(method=method, status=status, phase=phase, reason=report.FOCUS)
            with self.assertRaisesRegex(ValueError,"attribution"):
                report.check_rows({"h"}, method, [row])

    def test_archive(self):
        report.audit(report.run.ARCHIVE)
