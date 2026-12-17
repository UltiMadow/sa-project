"""Validate paired populations, proof origin and clause ablation."""

from unittest import TestCase

from evaluation import chc_disjunctions_report as report
from evaluation.chc_disjunctions_report import A, ARCH, B, CONTROL, E


class ReportTests(TestCase):
    def test_nested_guard_and_ordinary_guard(self):
        expr = ("(not (x0 == 1) or x2 <= 1) and "
                "(not (x1 == 0) or (not (x0 == 1) or x2 <= 3)) and "
                "(not (x0 == 0) or not (x1 == 1)) and (-x3 <= -4 or x2 <= 3)")
        counts, removed = report.split(expr)
        self.assertEqual(counts, dict(bit_pair="1", double_guard="1", arithmetic="1"))
        self.assertIn("x2 <= 1", removed["boolean"])
        self.assertNotIn("x1", removed["boolean"])
        self.assertNotIn("x3", removed["arithmetic"])

    def test_classifies_continuation_without_new_clauses(self):
        counts, removed = report.split("not (x0 == 1) and (not (x1 == 0) or -x2 <= -3)")
        self.assertFalse(removed)
        self.assertEqual(sum(map(int, counts.values())), 0)
        self.assertEqual(report.split("-x <= -2 or x <= 0")[1]["arithmetic"],"True")

    def test_wrong_stage_rejected(self):
        for method, key in ((A,"arithmetic"),(CONTROL,"boolean"),(E,"continued")):
            reason = next(r for r,k in report.REASONS.items() if k==key)
            with self.assertRaisesRegex(ValueError,"attribution"):
                report.check_rows({"x"},method,[dict(method=method,status="PROVED",phase="pairs",reason=reason)])

    def test_paired_regressions_and_control_are_separate(self):
        p = dict(status="PROVED",phase="ice")
        q = dict(status="PROVED",phase="pairs")
        v = dict(status="VIOLATED",phase="completion")
        t = dict(status="TIMEOUT",phase="")
        data = {ARCH: dict(a=p,b=t,c=t,d=t), E: dict(a=t,b=v,c=t,d=t),
                A: dict(a=t,b=v,c=q,d=t), B: dict(a=p,b=t,c=t,d=p)}
        work = report.targets(data)
        self.assertEqual((work[A],work[B],work[CONTROL]), ({"a"},{"b","c"},{"c"}))
        for label in report.TRIAL_METHODS:
            self.assertEqual(work[label], {"a","b","c"})
        # A new proof with no prior decision is never a regression.
        data[A] = data[B] = dict(a=p,b=v,c=q,d=t)
        self.assertFalse(report.TRIAL_METHODS.keys() & report.targets(data).keys())

    def test_archive(self):
        report.audit(report.run.ARCHIVE)
