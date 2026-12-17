"""Pair decisions by digest and check guard attribution independently of counts."""

import ast
import unittest

from evaluation import chc_guarded as run, chc_guarded_report as report
from loopinv.chc import load_chc
from loopinv.verify import solve


class GuardedReportTests(unittest.TestCase):
    def test_equal_totals_can_hide_swapped_decisions(self):
        p, t, v = ({"status": status} for status in ("PROVED", "TIMEOUT", "VIOLATED"))
        old = {"0": p, "1": t, "2": v}
        first = {"0": t, "1": p, "2": v}
        final = {"0": p, "1": t, "2": t}
        self.assertEqual(report.delta(old, first, "PROVED"), (0, 1, 1))
        data = dict(zip(report.ALL, (old, old, first, final)))
        self.assertEqual(report.pending(data), {report.B: {"0"}, report.C: {"1", "2"}})
        self.assertEqual(report.change("TIMEOUT", "PROVED", "PROVED"), "new")
        self.assertEqual(report.change("VIOLATED", "TIMEOUT", "VIOLATED"), "lost")

    def test_strip_top_level_guard_clauses_only(self):
        n, basic = report.split_proof("x0 <= 4 and (not (x1 == 0) or x2 <= 2) and x3 == 9")
        self.assertEqual(n, 1)
        self.assertEqual(ast.unparse(ast.parse(basic)), "x0 <= 4 and x3 == 9")
        self.assertEqual(report.split_proof("(not (x1 == 1) or x2 <= 4)"), (1, "True"))
        self.assertEqual(report.split_proof("x0 <= 5"), (0, "x0 <= 5"))

    def test_example_requires_conditional_proof(self):
        program = load_chc(run.bench.ROOT / "examples/guarded_switch.smt2")
        r = solve(program.loop, report.C)
        self.assertEqual(r["reason"], report.MASK_REASON)
        program.check_invariant(r["invariant"])
        n, plain = report.split_proof(r["invariant"])
        self.assertGreater(n, 0)
        with self.assertRaisesRegex(ValueError, "invariant violates"):
            program.check_invariant(plain)

    def test_wrong_method_and_missing_input_rejected(self):
        with self.assertRaises(ValueError):
            report.check_rows(["a"], report.B, [])
        with self.assertRaises(ValueError):
            report.check_rows(["a"], report.B, [{"method": report.C}])

    def test_archived_tables(self):
        report.audit(run.ARCHIVE)
