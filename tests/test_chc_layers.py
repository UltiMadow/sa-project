"""Offline checks for the paired CHC development comparison."""
import unittest

from evaluation import chc_layers as bench, chc_layers_report as report


class ComparisonTests(unittest.TestCase):
    def row(self, h, status):
        r = dict.fromkeys(bench.FIELDS, "")
        r.update(sha256=h, method=report.Q, status=status, import_ms="8", elapsed_ms="125",
                 phase="ice", initial_fixed="0", added_pairs="0")
        if status == "PROVED":
            r.update(property_hit="Q", evidence="rule-model", certificate="x0 <= 1")
        elif status == "VIOLATED":
            r.update(evidence="trace", certificate="{}")
        return r

    def test_equal_totals_can_hide_lost_decisions(self):
        before = {"a": self.row("a", "PROVED"), "b": self.row("b", "UNKNOWN"),
                  "c": self.row("c", "VIOLATED")}
        after = {"a": self.row("a", "UNKNOWN"), "b": self.row("b", "PROVED"), "c": before["c"]}
        self.assertEqual(report.delta(before, after, "PROVED"), (0, 1, 1))
        self.assertEqual(report.delta(before, after, "VIOLATED"), (1, 0, 0))

    def test_check_rows(self):
        a, b = self.row("a", "PROVED"), self.row("b", "VIOLATED")
        self.assertEqual(report.check_rows({"a", "b"}, report.Q, [b, a]), {"a": a, "b": b})
        for records in ([a], [a, b, b], [a, dict(b, sha256="outside")],
                        [a, dict(b, certificate="")], [dict(a, initial_fixed="2"), b],
                        [dict(a, method=report.LAYERED), b], [dict(a, property_hit="", added_pairs="2"), b],
                        [a, dict(b, status="TIMEOUT", evidence="", certificate="")]):
            with self.assertRaises(ValueError):
                report.check_rows({"a", "b"}, report.Q, records)

    def test_serial_panel_is_the_union_of_lost_ids_only(self):
        status = {"PROVED": self.row("a", "PROVED"), "UNKNOWN": self.row("a", "UNKNOWN")}
        data = {
            report.ORIGINAL: {"a": status["PROVED"], "b": status["UNKNOWN"]},
            report.FRESH: {"a": status["UNKNOWN"], "b": status["PROVED"]},
            report.Q: {"a": status["PROVED"], "b": status["UNKNOWN"]},
            report.LAYERED: {"a": status["UNKNOWN"], "b": status["PROVED"]},
        }
        self.assertEqual(report.loss_ids(data), {report.Q: {"b"}, report.LAYERED: {"a"}})

    def test_archive(self):
        report.audit(bench.ARCHIVE)
