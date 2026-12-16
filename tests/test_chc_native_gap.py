"""Dev gap selection and finite-language evidence on small synthetic CHCs."""

import unittest

from evaluation import chc_native_gap as run, chc_native_language as lang
from loopinv.chc import parse_chc
from loopinv.ice import Budget, SearchStopped


class NativeGapTests(unittest.TestCase):
    def test_union_is_paired_and_deduplicated(self):
        flags = [(1, 1), (1, 0), (0, 1), (0, 0), (1, 1)]
        table = {i: {m: {"status": "PROVED" if b else "TIMEOUT"}
                     for m, b in zip(("spacer", "golem"), pair)} for i, pair in enumerate(flags)}
        main = {i: {"status": "PROVED" if i == 4 else "TIMEOUT"} for i in table}
        self.assertEqual(run.select_gap(main, table), {0: "spacer+golem", 1: "spacer", 2: "golem"})
        main[1]["status"] = "VIOLATED"
        with self.assertRaises(ValueError):
            run.select_gap(main, table)
        del main[1]
        with self.assertRaises(ValueError):
            run.select_gap(main, table)

    def compare(self, source, kind):
        p = parse_chc("(set-logic HORN)" + source)
        self.assertEqual(lang.language(p.layout.tagged, p.sorts.count("Bool"), "relations"), kind)
        self.assertEqual(lang.eliminate(p, "unary", Budget(3000))["status"], "NO")
        proof = lang.eliminate(p, kind, Budget(3000))
        self.assertEqual(proof["status"], "YES")
        p.check_invariant(proof["certificate"])
        return proof["certificate"]

    def test_location_specific_bounds(self):
        proof = self.compare("""
            (declare-fun A (Int) Bool)
            (declare-fun B (Int) Bool)
            (assert (A 0))
            (assert (forall ((x Int)) (=> (A x) (B (+ x 1)))))
            (assert (forall ((x Int)) (=> (B x) (A (- x 1)))))
            (assert (=> (A 1) false))""", "local-unary")
        self.assertIn("pc != 1", proof)

    def test_pairwise_bits(self):
        self.compare("""
            (declare-fun R (Bool Bool) Bool)
            (assert (R true true))
            (assert (R false false))
            (assert (forall ((x Bool) (y Bool)) (=> (R x y) (R y x))))
            (assert (=> (R true false) false))""", "bit-pairs")

    def test_sum_directions(self):
        self.compare("""
            (declare-fun R (Int Int) Bool)
            (assert (R 0 0))
            (assert (forall ((x Int) (y Int)) (=> (R x y) (R (+ x 1) (- y 1)))))
            (assert (=> (R 1 0) false))""", "octagon")

    def test_initial_rule_needs_recheck(self):
        p = parse_chc("""(set-logic HORN)
            (declare-fun R (Int) Bool)
            (assert (forall ((x Int)) (=> (or (= x 1) (= x 2)) (R x))))
            (assert (forall ((x Int)) (=> (R x) (R x))))
            (assert (=> (R 3) false))""")
        result = lang.eliminate(p, "unary", Budget(3000))
        self.assertEqual(result["status"], "YES")
        self.assertGreaterEqual(result["updates"], 2)
        # A stopped SMT query cannot establish insufficiency of the language.
        with self.assertRaises(SearchStopped):
            lang.eliminate(p, "unary", Budget(0))

    def test_unsafe_and_unreachable_edges(self):
        p = parse_chc("""(set-logic HORN)
            (declare-fun A (Int) Bool)
            (declare-fun B (Int) Bool)
            (assert (A 0))
            (assert (forall ((x Int)) (=> (B x) (B (+ x 1)))))
            (assert (=> (B 0) false))""")
        result = lang.eliminate(p, "local-unary", Budget(3000))
        self.assertIn("False", result["certificate"])
        self.assertEqual(lang.eliminate(p, "octagon", Budget(3000))["status"], "YES")

    def test_backward_induction_and_forward_prefixes(self):
        src = """(set-logic HORN)
            (declare-fun R (Int) Bool)
            (assert (R 0))
            (assert (=> (R 0) (R 0)))
            (assert (=> (R 1) (R 2)))
            (assert (=> (R 2) false))"""
        loop = parse_chc(src).loop
        self.assertEqual(lang.induction(loop, Budget(3000), 1)["status"], "OPEN")
        self.assertEqual(lang.induction(loop, Budget(3000)), dict(status="INDUCTIVE", depth=2))
        with self.assertRaises(ValueError):
            lang.check_depth(loop, 1, Budget(3000))
        unsafe = parse_chc(src.replace("(assert (R 0))", "(assert (R 1))")).loop
        self.assertEqual(lang.induction(unsafe, Budget(3000))["violation_depth"], 1)
        with self.assertRaises(ValueError):
            lang.check_depth(unsafe, 2, Budget(3000))

    def test_model_dependency_and_invalid_witness(self):
        from evaluation import chc_native_check as check
        program = parse_chc("""(set-logic HORN)
            (declare-fun R (Bool Int) Bool)
            (assert (R true 0))
            (assert (R false 1))
            (assert (forall ((b Bool) (x Int)) (=> (R b x) (R b x))))
            (assert (=> (R true 1) false))""")
        model = "(define-fun R ((b Bool) (x Int)) Bool (or (not b) (= x 0)))"
        result = check.examine(program, model)
        self.assertEqual(result["status"], "CHECKED")
        self.assertEqual((result["mixed"], result["drop_mixed"]), (1, "bad"))
        self.assertEqual(result["drop_guarded"], "bad")
        self.assertEqual(check.hints(program)["bool_eq"], False)
        self.assertEqual(check.original_assertions("(assert (R true 0))", model), "pass")
        self.assertEqual(check.original_assertions("(assert (R true 1))", model), "sat@1")
        rejected = check.examine(program, "(define-fun R ((b Bool) (x Int)) Bool true)")
        self.assertEqual(rejected["status"], "REJECTED")
        with self.assertRaises(ValueError):
            check.terms(program, model + "(check-sat)")

    def test_boolean_equality_preserves_semantics_but_loses_entry_hints(self):
        from evaluation import chc_native_check as check
        program = parse_chc("""(set-logic HORN)
            (declare-fun R (Bool Int) Bool)
            (assert (forall ((b Bool) (x Int)) (=> (= b (= x 0)) (R b x))))
            (assert (forall ((b Bool) (x Int)) (=> (R b x) (R b x))))
            (assert (=> (R true 1) false))""")
        hints = check.hints(program)
        self.assertTrue(hints["bool_eq"])
        self.assertFalse(hints["entry_exact"])
        self.assertEqual(hints["symbolic_pairs"], 0)
        program.check_invariant("x0 != 1 or x1 == 0")

    def test_archive_pairing_and_regeneration(self):
        from evaluation import chc_native_report as report
        report.audit(run.ARCHIVE)
