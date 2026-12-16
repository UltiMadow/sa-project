"""Coverage, attribution and certificate checks for CHC portfolio reports."""

from unittest import TestCase

from evaluation import chc_layers as bench, chc_portfolio as run, chc_portfolio_report as report


class PortfolioReportTests(TestCase):
    def test_early_type_and_bound(self):
        row = dict.fromkeys(bench.FIELDS, "") | dict(
            method=report.E, sha256="x", status="VIOLATED", evidence="trace", phase="early-bmc",
            certificate='{"source":"bmc","depth":2}', elapsed_ms="45", import_ms="15",
            initial_fixed="0", added_pairs="0", queries="4", samples="0", rounds="1")
        self.assertEqual(report.check_rows({"x"}, report.E, [row]), {"x": row})
        for changes in (dict(initial_fixed="3"), dict(certificate='{"source":"bmc","depth":17}'),
                        dict(method=report.D), dict(status="PROVED"), dict(elapsed_ms="10001")):
            with self.assertRaises(ValueError):
                report.check_rows({"x"}, changes.get("method", report.E), [row | changes])
        for invalid in ([], [row, row], [row | {"sha256": "wrong"}]):
            with self.assertRaises(ValueError):
                report.check_rows({"x"}, report.E, invalid)

    def test_lost_decisions_checked_once(self):
        def cases(decided):
            return {key: {"status": "PROVED" if key in decided else "TIMEOUT"} for key in "abcd"}
        data = {report.ARCHIVED: cases("ab"), report.C: cases("bc"),
                report.D: cases("bd"), report.E: cases("ac")}
        self.assertEqual(report.losses(data), {report.D: {"a", "c"}, report.E: {"b", "d"}})

    def test_dev_archive(self):
        report.audit(run.ARCHIVE)
