"""Pair new decisions by input, distinguish proof source from timing variation."""

from unittest import TestCase

from evaluation import chc_locations as runner, chc_locations_report as report
from evaluation.chc_locations_report import ARCH, C, D, E, LONG


def row(status, phase="ice", reason=""):
    return dict(status=status, phase=phase, reason=reason, elapsed_ms="100", queries="3", rounds="2")


class LocationReportTests(TestCase):
    def test_keep_separate_rechecks_and_long_ice_cohort(self):
        timeout = row("TIMEOUT", "")
        proof = row("PROVED")
        local = row("PROVED", "location", report.BACKWARD)
        error = row("VIOLATED")
        data = {ARCH: dict(a=proof, b=timeout, c=timeout, d=timeout),
                C: dict(a=timeout, b=error, c=timeout, d=timeout),
                D: dict(a=timeout, b=error, c=local, d=timeout),
                E: dict(a=local, b=timeout, c=timeout, d=proof)}
        # The archived proof at a is a recovery. d is a win of the old pipeline.
        self.assertEqual(report.targets(data), {D: {"a"}, E: {"b", "c"}, LONG: {"c"}})
        records = list(report.comparison({h: dict(sha256=h) for h in "abcd"}, data,
                                         {(E, "b"): "VIOLATED", (LONG, "c"): "TIMEOUT"}))
        self.assertEqual(records[0]["proof_delta"], "new")
        self.assertEqual(records[0][E+"_phase"], "backward")
        self.assertEqual(records[1]["violation_delta"], "lost")
        self.assertEqual(records[1]["E_recheck"], "VIOLATED")
        self.assertEqual(records[2]["long_ice"], "TIMEOUT")
        self.assertEqual(records[3]["long_ice"], "")

    def test_wrong_phase_or_profile_rejected(self):
        for method, reason, phase in ((C, report.BACKWARD, "location"), (D, report.MASKS, "location"),
                                       (E, report.MASKS, "ice"), (LONG, "", "location")):
            with self.subTest(method=method), self.assertRaisesRegex(ValueError, "location"):
                report.check_rows({"a"}, method, [dict(row("PROVED", phase, reason), method=method)])

    def test_reject_unknown_profile_before_loading_inputs(self):
        with self.assertRaises(ValueError):
            runner.run(None, ["unknown"], 1)

    def test_unpaired_extra_rows_rejected(self):
        empty = {m: {} for m in report.ALL}
        with self.assertRaisesRegex(ValueError, "unpaired"):
            report.generated(({}, {}, empty), [{"method": LONG, "sha256": "x"}])

    def test_archive_matches_raw_results(self):
        report.audit(runner.ARCHIVE)
