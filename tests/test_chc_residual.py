"""Regression tests for the dev-only residual proof-gap analysis."""

from itertools import product
from unittest import TestCase

import z3

from evaluation import chc_residual as run, chc_residual_models as models, chc_residual_pairs as pairs
from evaluation import chc_residual_report as report, chc_residual_samples as samples
from loopinv import guarded
from loopinv.chc import parse_chc
from loopinv.ice import Budget


class SampleTests(TestCase):
    def test_forced_chain_must_reach_negative(self):
        s = samples.points([("initialization", (1,), None), ("preservation", (1,), (2,)),
                            ("preservation", (2,), (3,)), ("exit", (3,), None)])
        self.assertFalse(samples.consistent(s, {1, 2, 4}))
        self.assertFalse(samples.convex(s, []))

    def test_convexity_depends_on_boolean_valuation(self):
        s = samples.points([("initialization", (0,0), None), ("initialization", (0,2), None),
                            ("exit", (0,1), None)])
        self.assertFalse(samples.convex(s, [0]))
        s = samples.points([("initialization", (1,0), None), ("initialization", (1,2), None),
                            ("exit", (0,1), None)])
        self.assertTrue(samples.convex(s, [0]))

    def test_two_guards_can_separate_an_exception(self):
        bank = dict(bits=[0,1], guards=[0,1], axes=[[(2,1)]], constants=[0],
                    examples=[("initialization", (1,0,2), None), ("initialization", (0,1,2), None),
                              ("initialization", (0,0,0), None), ("exit", (0,0,2), None)])
        result = samples.expand(bank)
        self.assertTrue(result["two_guards"])
        self.assertFalse(result["bool_pairs"])
        self.assertFalse(result["thresholds"])

    def test_extra_rejection_bits_have_the_printed_semantics(self):
        loop = parse_chc("""
        (declare-fun A (Bool Bool Int) Bool)
        (assert (A true false 0))
        (assert (=> (A false false 1) false))""").loop
        bank = pairs.extended(guarded.GuardedSearch)(loop, (), Budget(2000))
        for p in product((0,1),(0,1),(-3,0,2)):
            mask = bank.reject(p)
            for i in range(bank.offset, bank.levels[-1]):
                self.assertEqual(bool(mask & (1<<i)), not bank.decode(i).holds(p))


class DiagnosticTests(TestCase):
    def test_mixed_vs_boolean_only_and_multiple_arithmetic_comparisons(self):
        x,y,z = z3.Ints("x y z")
        b,c = z3.Bools("b c")
        self.assertEqual(models.tags(z3.Or(b,c)), {"bool_only"})
        self.assertEqual(models.tags(z3.Or(b,c,x>=3)), {"many_bits"})
        self.assertEqual(models.tags(z3.Or(b,x>=3,x+y-z<=2)), {"many_comparisons","large_support"})
        self.assertIn("excluded_value", models.tags(z3.Not(x==0)))
        self.assertFalse(models.tags(z3.ForAll(x,x==x)))

    def test_termination_priority_and_budget_validation(self):
        row = dict(attempts=[dict(reason="time budget exhausted", fallback="inconsistent",
                                  cap_ms=2000, rounds=129)], mode="profile", status="TIMEOUT", elapsed_ms=10000)
        self.assertEqual(report.stop(row),"inconsistent")
        with self.assertRaisesRegex(ValueError, "diagnostic"):
            report.validate(row,"profile")
        self.assertEqual(report.local_stop(dict(location=dict(viable=False,stop="no hypothesis",
                                                            mask_samples=127))),"inconsistent")

    def test_archive_matches_frozen_E_and_development_gap(self):
        report.audit(run.ARCHIVE)
