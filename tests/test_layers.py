"""Synthetic CHCs for the independent Q and feedback-driven pool profiles."""

import unittest
from unittest.mock import patch

from loopinv.chc import parse_chc
from loopinv.ice import Budget, Counterexample, Predicate, SearchStopped
from loopinv.layers import extension
from loopinv.properties import PropertyCandidate
from loopinv.synthesis import fixed_predicates, synthesize
from loopinv.verify import solve


BOOL = """
(declare-fun R (Bool Bool Bool) Bool)
(assert (forall ((b Bool)) (R b b true)))
(assert (forall ((b Bool) (c Bool) (f Bool)) (=> (R b c f) (R c b f))))
(assert (forall ((b Bool) (c Bool)) (=> (R b c false) false)))
"""


def pair(sign):
    return parse_chc(f"""
        (declare-fun R (Int Int) Bool)
        (assert (R 0 0))
        (assert (R 1 {sign}))
        (assert (R -1 {-sign}))
        (assert (forall ((x Int) (y Int)) (=> (R x y) (R y x))))
        (assert (=> (R 0 1) false))""")


class IndependentQTests(unittest.TestCase):
    def test_printable_q_skips_pool_even_with_unprintable_entry(self):
        p = parse_chc(BOOL)
        self.assertFalse(p.loop.syntax.entry_exact)
        self.assertTrue(p.loop.syntax.post_exact)
        self.assertFalse(p.loop.syntax.property_exact)
        with patch("loopinv.synthesis.fixed_predicates", side_effect=AssertionError):
            for method in ("independent-q", "layered"):
                r = solve(p.loop, method)
                self.assertEqual((r["status"], r["property_hit"], r["initial_fixed"]), ("PROVED", "Q", 0))
                p.check_invariant(r["invariant"])
        with self.assertRaises(ValueError):
            PropertyCandidate(p.loop, "P_or_Q").display(p.loop.names)

    def test_old_mode_and_exact_entry(self):
        old = synthesize(parse_chc(BOOL).loop, property_candidates="both-fresh")
        self.assertIsNone(old.properties)
        new = synthesize(pair(1).loop, property_candidates="both-fresh", independent_q=True, max_rounds=2)
        self.assertEqual([x["kind"] for x in new.properties["attempts"]], ["Q", "P_or_Q"])

    def test_real_initial_condition_rejects_false_q(self):
        p = parse_chc(BOOL.replace("(R b b true)", "(R b b false)"))
        r = synthesize(p.loop, independent_q=True, property_candidates="both-fresh")
        self.assertEqual([x["kind"] for x in r.properties["attempts"]], ["Q"])
        self.assertEqual(r.properties["attempts"][0]["example"]["phase"], "initialization")
        for method in ("independent-q", "layered"):
            answer = solve(p.loop, method, max_depth=1)
            self.assertEqual(answer["status"], "VIOLATED")
            p.check_trace(answer["trace"])

    def test_inexact_post_never_prints_placeholder(self):
        p = parse_chc("""
            (declare-fun R (Int) Bool)
            (assert (R 0))
            (assert (forall ((x Int)) (=> (R x) (R (+ x 1)))))
            (assert (forall ((x Int)) (=> (and (R x) (= (mod x 2) 1)) false)))""")
        self.assertFalse(p.loop.syntax.post_exact)
        self.assertIsNone(synthesize(p.loop, independent_q=True, property_candidates="post").properties)
        with self.assertRaises(ValueError):
            PropertyCandidate(p.loop, "Q").display(p.loop.names)
        r = solve(p.loop, "layered", max_depth=1)
        self.assertEqual(r["status"], "VIOLATED")
        p.check_trace(r["trace"])


class LayeredTests(unittest.TestCase):
    def test_unary_pool_is_exact_prefix(self):
        l = pair(1).loop
        original = fixed_predicates(l, Budget(1000))
        unary = fixed_predicates(l, Budget(1000), unary=True)
        self.assertEqual(unary, original[:len(unary)])
        self.assertEqual(len(unary), 1+2*len(l.names)*len(l.constants))
        self.assertEqual(len(original), 1+len(l.names)*(len(l.names)+1)*len(l.constants))
        self.assertEqual(unary[0], Predicate((0, 0), -1))

    def test_feedback_adds_pair_bounds_and_replays_history(self):
        for sign in (1, -1):
            p = pair(sign)
            r = synthesize(p.loop, mode="adaptive-linear", max_disjunctions=0, max_linear=0, layered=True)
            self.assertEqual(r.status, "PROVED")
            self.assertGreater(r.candidate_counts["pairs"], 0)
            self.assertGreater(r.adaptive["replayed_examples"], 0)
            self.assertTrue(any(a.coefficients == (-sign, 1) for a in r.invariant))
            p.check_invariant(" and ".join(a.display(p.loop.names) for a in r.invariant))
            out = solve(p.loop, "layered")
            self.assertEqual(out["status"], "PROVED")
            self.assertGreater(out["added_pairs"], 0)
            p.check_invariant(out["invariant"])

    def test_implications_and_conflicting_points(self):
        l = pair(1).loop
        history = [Counterexample("initialization", (0, 0)),
                   Counterexample("preservation", (0, 0), (1, 1)),
                   Counterexample("exit", (0, 1))]
        pool = fixed_predicates(l, Budget(1000), unary=True)
        added = extension(l, pool, history, Budget(1000))
        self.assertIn(Predicate((-1, 1), 0), added)
        self.assertFalse(extension(l, pool + added, history, Budget(1000)))
        history.append(Counterexample("preservation", (1, 1), (0, 1)))
        self.assertFalse(extension(l, pool, history, Budget(1000)))
        with self.assertRaises(SearchStopped):
            extension(l, pool, history, Budget(0))

    def test_incompatible_mode_rejected(self):
        with self.assertRaises(ValueError):
            synthesize(pair(1).loop, layered=True, mode="fixed")
