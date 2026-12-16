"""Small independent checks for the development-gap diagnosis."""

import ast
import unittest
from pathlib import Path

from evaluation import chc_gap as gap, chc_gap_check as check, chc_gap_report as report
from loopinv.chc import parse_chc
from loopinv.ice import Budget, Predicate
from loopinv.synthesis import fixed_predicates

BOOL = """
(declare-fun R (Bool Bool Bool) Bool)
(assert (forall ((b Bool)) (R b b true)))
(assert (forall ((b Bool) (c Bool) (f Bool)) (=> (R b c f) (R c b f))))
(assert (forall ((b Bool) (c Bool)) (=> (R b c false) false)))
"""
SUM = """
(declare-fun R (Int Int) Bool)
(assert (forall ((x Int)) (R x (- x))))
(assert (forall ((x Int) (y Int)) (=> (R x y) (R (+ x 1) (- y 1)))))
(assert (forall ((x Int) (y Int)) (=> (and (R x y) (not (= (+ x y) 0))) false)))
"""
UNSAFE = """
(declare-fun R (Int) Bool)
(assert (R 0))
(assert (forall ((x Int)) (=> (R x) (R (+ x 1)))))
(assert (=> (R 1) false))
"""


class GapTests(unittest.TestCase):
    def test_select_by_status_only(self):
        def case(dt, ours):
            return {"ice-dt": {"status": dt}, "quadratic": {"status": ours}}
        table = {"a": case("PROVED", "PROVED"), "b": case("PROVED", "TIMEOUT"),
                 "c": case("UNKNOWN", "TIMEOUT"), "d": case("PROVED", "UNKNOWN")}
        self.assertEqual(gap.select_gap(table), ["b", "d"])

    def test_negated_integer_test(self):
        total, different, signed, single = check.split_literals(("x", "y"), "not (x - y <= -2)")
        self.assertEqual((total, different), (1, 1))
        self.assertEqual(single, Predicate((-1, 1), 1))
        self.assertEqual(signed, {single, Predicate((1, -1), -2)})
        self.assertTrue(single.holds((-1, 0)))
        self.assertFalse(single.holds((-2, 0)))

    def test_property_gate_is_independent_of_inductiveness(self):
        p = parse_chc(BOOL)
        row = check.inspect_certificate(p, "not (x2 <= 0)")
        self.assertEqual((row["entry_exact"], row["post_exact"], row["property_enabled"]), (0, 1, 0))
        self.assertEqual(row["entry_blockers"], "bool-eq")
        self.assertEqual((row["kind"], row["fixed"]), ("bool", "YES"))
        gap.check_post(p, Budget(2000))
        p.check_invariant(ast.unparse(p.loop.syntax.exit))

    def test_boolean_difference_is_also_a_unary_conjunction(self):
        p = parse_chc("""
            (declare-fun R (Bool Bool) Bool)
            (assert (R false true))
            (assert (forall ((x Bool) (y Bool)) (=> (R x y) (R x y))))
            (assert (=> (R true false) false))
        """)
        row = check.inspect_certificate(p, "x0 - x1 <= -1")
        self.assertEqual((row["kind"], row["unary_conj"]), ("pair", "YES"))
        p.check_invariant("x0 <= 0 and -x1 <= -1")

    def test_post_cannot_skip_inductiveness(self):
        with self.assertRaisesRegex(ValueError, "original rule"):
            gap.check_post(parse_chc(UNSAFE), Budget(2000))

    def test_pool_and_conjunction_completeness(self):
        p = parse_chc(SUM)
        fixed = fixed_predicates(p.loop, Budget(2000))
        unary = gap.unary_predicates(p.loop, Budget(2000))
        self.assertEqual(unary, fixed[:len(unary)])
        self.assertEqual(len(fixed)-len(unary), 2*len(p.loop.constants))
        self.assertEqual(check.houdini(p, fixed)[0], "NO")
        self.assertEqual(check.houdini(p, fixed + list(check.extended_atoms(p.loop)))[0], "YES")
        self.assertEqual(check.houdini(p, fixed, 0), ("UNKNOWN", 0))

    def test_successor_eliminates_noninductive_atom(self):
        p = parse_chc(UNSAFE)
        self.assertEqual(check.houdini(p, [Predicate((1,), 0)]), ("NO", 2))

    def test_isolated_post_probe(self):
        package = Path(__file__).resolve().parents[1] / "loopinv"
        good = gap.run_one(("a", BOOL.encode(), "post"), package=package, limit_ms=10000, memory=2**30)
        self.assertEqual((good["status"], good["verified"], good["certificate"]), ("PROVED", 1, "@native-Q"))
        bad = gap.run_one(("b", UNSAFE.encode(), "post"), package=package, limit_ms=10000, memory=2**30)
        self.assertEqual((bad["status"], bad["reason"]), ("UNKNOWN", "preservation"))

    def test_matrix_rejects_missing_duplicate_or_mislabelled_records(self):
        rows = [dict.fromkeys(gap.FIELDS, "") | dict(sha256="a", mode=m, status="UNKNOWN", elapsed_ms="10")
                for m in gap.MODES]
        self.assertEqual(len(report.matrix(["a"], rows)["a"]), 4)
        for invalid in (rows[1:], rows + rows[:1], rows[:-1]+[dict(rows[-1], status="PROVED")],
                        rows[:-1]+[dict(rows[-1], sha256="other")]):
            with self.assertRaises(ValueError):
                report.matrix(["a"], invalid)

    def test_archive(self):
        report.audit(gap.ARCHIVE)
