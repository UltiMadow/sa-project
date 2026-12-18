"""Integrity of the frozen error-detection comparison."""

from unittest import TestCase

from evaluation import chc_violations as study


class ViolationTests(TestCase):
    def test_rotation(self):
        a,b,c = study.MODES
        self.assertEqual([m for _,m in study.jobs("cba")],[a,b,c,b,c,a,c,a,b])

    def test_malformed_data(self):
        rows = [dict(sha256=h,method=m,status="TIMEOUT",elapsed_ms=10000) for h,m in study.jobs(["a"])]
        self.assertEqual(len(study.index(["a"],rows)),3)
        for malformed in (rows[:-1],rows[::-1], [dict(rows[0],elapsed_ms=1),*rows[1:]],
                          [dict(rows[0],status="PROVED"),*rows[1:]]):
            with self.assertRaises(ValueError):
                study.index(["a"],malformed)

    def test_archive(self):
        study.audit(study.ARCHIVE)
