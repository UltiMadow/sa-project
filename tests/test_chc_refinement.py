"""Provenance and comparison integrity for Boolean region refinement."""

from unittest import TestCase

from evaluation import chc_refinement_report as report
from evaluation.chc_refinement_report import AB, ARCH, C, D


class ReportTests(TestCase):
    def test_fixed_and_dynamic_cohorts(self):
        decided, unknown = dict(status="PROVED"), dict(status="TIMEOUT")
        data = {m: dict(gain=unknown, drift=unknown, loss=decided, same=decided,
                        previous=decided) for m in report.ALL}
        data[ARCH]["drift"] = decided
        data[C]["gain"] = decided
        data[D]["loss"] = unknown
        previous = {"previous"}
        self.assertEqual(report.targets(data, previous), {"gain","drift","loss","previous"})
        with self.assertRaisesRegex(ValueError, "incomplete"):
            report.validate(data,previous,[])

    def test_old_method_cannot_claim_new_proof(self):
        for method, phase, status in ((AB,"pairs","PROVED"), (C,"location","PROVED"),
                                      (D,"pairs","VIOLATED")):
            row = dict(method=method, reason=report.CONTEXT, phase=phase, status=status)
            with self.assertRaisesRegex(ValueError, "attribution"):
                report.check_rows({"h"},method,[row])

    def test_grants_and_extra_rounds_are_distinct_from_regular_work(self):
        row = dict.fromkeys(report.EXTRA,"")
        row.update(context_rounds="192",context_grant_ms="0.0",pair_extra="0")
        self.assertFalse(report.extended(row))
        self.assertTrue(report.extended(dict(row,location_extra="1")))
        self.assertTrue(report.extended(dict(row,context_grant_ms="100")))

    def test_repeat_only_adds_new_changes(self):
        from evaluation.chc_refinement_repeat import REPEAT, additional
        solved, timeout = dict(status="PROVED"), dict(status="TIMEOUT")
        data = {m:dict(old=solved, new=solved, same=solved) for m in report.ALL}
        data[REPEAT] = dict(old=timeout,new=timeout,same=solved)
        paired = additional(data,{(AB,"old"):[]})
        self.assertEqual(paired[D],{"new":timeout})
        self.assertEqual(paired[C],{"new":solved})

    def test_repeat_archive(self):
        from evaluation.chc_refinement_repeat import audit
        audit(report.run.ARCHIVE)

    def test_archive(self):
        report.audit(report.run.ARCHIVE)
