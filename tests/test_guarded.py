"""Regression tests for partial atom extraction and guarded ICE."""

import unittest
from itertools import product
from unittest.mock import patch

import z3

from loopinv.chc import parse_chc
from loopinv.guarded import GuardedSearch, repair
from loopinv.ice import Budget, Counterexample, Disjunction, SearchStopped
from loopinv.model import ExpressionParser
from loopinv.relational import partial_comparisons
from loopinv.synthesis import syntax_atoms, synthesize
from loopinv.verify import solve


TOGGLE = """
    (declare-fun R (Bool Int) Bool)
    (assert (R true 0))
    (assert (R false 1))
    (assert (forall ((b Bool) (x Int)) (=> (R b x) (R (not b) (- 1 x)))))
    (assert (=> (R true 1) false))"""


class PartialTests(unittest.TestCase):
    def test_subterms_in_boolean_equivalence(self):
        x, bit = z3.Ints("x bit")
        parser = ExpressionParser(("x", "bit"))
        expr = z3.And((bit == 1) == (x >= 2), x % 2 == 0, z3.Not(x >= 10))
        hints = partial_comparisons([expr], (x, bit), parser, Budget(500))
        atoms = syntax_atoms(parser, hints, Budget(500))
        shown = {item.display(("x", "bit")) for item in atoms}
        self.assertTrue({"-x <= -2", "x <= 1", "x <= 9", "bit == 1"} <= shown)
        self.assertFalse(any("%" in a for a in shown))

    def test_future_and_bound_symbols_never_become_coordinates(self):
        x, nxt, local = z3.Ints("x after local")
        expr = z3.And(x <= 1, nxt == 4, z3.Exists([local], local + x > 2))
        parser = ExpressionParser(("x",))
        hints = partial_comparisons([expr], (x,), parser, Budget(500))
        self.assertEqual([a.display(("x",)) for a in syntax_atoms(parser, hints, Budget(500))], ["x <= 1"])
        with self.assertRaises(SearchStopped):
            partial_comparisons([expr], (x,), parser, Budget(0))

    def test_no_partial_whole_formula(self):
        p = parse_chc("""
            (declare-fun R (Bool Int) Bool)
            (assert (forall ((b Bool) (x Int)) (=> (= b (>= x 2)) (R b x))))
            (assert (forall ((x Int) (b Bool)) (=> (and (R b x) (= b (>= x 1))) (R b x))))
            (assert (=> (R true 1) false))""")
        self.assertFalse(p.loop.syntax.entry_exact)
        r = synthesize(p.loop, mode="adaptive-linear", partial_atoms=True,
                       property_candidates="both-fresh", max_rounds=1)
        self.assertIsNone(r.properties)
        self.assertGreater(r.candidate_counts["partial_entry"], 0)
        self.assertGreater(r.candidate_counts["partial_guards"], 0)
        self.assertFalse(p.loop.syntax.entry_exact)

    def test_tagged_payload_has_no_unconditional_bit(self):
        p = parse_chc("""
            (declare-fun A (Bool) Bool)
            (declare-fun B (Int) Bool)
            (assert (A true))
            (assert (=> (A true) (B 2)))
            (assert (=> (B 1) false))""")
        self.assertEqual(p.loop.bool_slots, ())
        self.assertEqual(p.loop.names[0], "pc")


class MaskTests(unittest.TestCase):
    def setUp(self):
        self.p = parse_chc(TOGGLE)
        self.learner = GuardedSearch(self.p.loop, (), Budget(1000))

    def test_implicit_columns_equal_materialized_predicates(self):
        learner = self.learner
        for point in product((-1, 0, 1, 2), range(-3, 4)):
            mask = learner.reject(point)
            for i in range(learner.levels[-1]):
                item = learner.decode(i)
                self.assertEqual(bool(mask & 1 << i), not item.holds(point))

    def test_guard_learned_from_examples_and_preservation(self):
        history = [Counterexample("initialization", (1, 0)), Counterexample("exit", (1, 1)),
                   Counterexample("preservation", (1, 0), (0, 1))]
        learned = self.learner.select(history, Budget(500))
        self.assertTrue(any(isinstance(c, Disjunction) for c in learned))
        for state, expected in (((1, 0), True), ((0, 1), True), ((1, 1), False)):
            self.assertEqual(all(p.holds(state) for p in learned), expected)
        history.append(Counterexample("preservation", (0, 1), (1, 1)))
        self.assertIsNone(self.learner.select(history, Budget(500)))

    def test_guarded_two_variable_separator(self):
        program = parse_chc("""
            (declare-fun S (Bool Int Int) Bool)
            (assert (S false 0 0))
            (assert (=> (S true 1 0) false))""")
        search = GuardedSearch(program.loop, (), Budget(500))
        # This negative's integer projection coincides with a positive's.
        # At b=true both coordinates lie in the positive coordinate ranges.
        positive = [(0, 1, 0), (1, 0, 0), (1, 1, 1)]
        history = [Counterexample("initialization", p) for p in positive]
        neg = (1, 1, 0)
        history.append(Counterexample("exit", neg))
        result = search.select(history, Budget(500))
        self.assertTrue(all(atom.holds(p) for atom in result for p in positive))
        self.assertFalse(all(atom.holds(neg) for atom in result))
        self.assertTrue(any(isinstance(atom, Disjunction) and all(atom.right.coefficients[1:])
                            for atom in result))

    def test_thresholds_retain_large_program_constants(self):
        p = parse_chc("""
            (declare-fun R (Bool Int) Bool)
            (assert (R true 0))
            (assert (forall ((x Int)) (=> (and (R true x) (> x 10)
                (or (= x 1) (= x 2) (= x 3) (= x 4) (= x 11))) (R false x))))
            (assert (=> (R false 9) false))""")
        learner = GuardedSearch(p.loop, (), Budget(500))
        self.assertIn(10, learner.constants)
        self.assertIn(-10, learner.constants)

    def test_unsupported_is_not_proved(self):
        self.assertIsNone(repair(1, [2], [], Budget(100)))
        with self.assertRaises(SearchStopped):
            self.learner.select([], Budget(0))
        with self.assertRaises(ValueError):
            synthesize(self.p.loop, mode="adaptive-linear", guarded_linear=True)

    def test_certificate_on_original_rules(self):
        result = solve(self.p.loop, "guarded-linear")
        self.assertEqual(result["status"], "PROVED")
        self.assertGreater(result["atom_stats"]["guarded_clauses"], 0)
        self.p.check_invariant(result["invariant"])

    def test_fallback_replays_history(self):
        select = GuardedSearch.select
        with patch.object(GuardedSearch, "select",
                          lambda self, history, budget: select(self, history, budget) if not history else None):
            result = solve(self.p.loop, "guarded-linear")
        self.assertEqual(result["status"], "PROVED")
        self.p.check_invariant(result["invariant"])

    def test_early_trace_still_checked(self):
        p = parse_chc(TOGGLE.replace("R true 1", "R true 0"))
        for method in ("probe-first", "partial-atoms", "guarded-linear"):
            r = solve(p.loop, method)
            self.assertEqual((r["status"], r["phase"]), ("VIOLATED", "early-bmc"))
            p.check_trace(r["trace"])
