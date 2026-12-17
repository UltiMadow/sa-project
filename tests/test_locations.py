"""Exact graph composition, local ICE consistency, and sound portfolio fallback."""

from pathlib import Path
from unittest import TestCase
from unittest.mock import patch

import z3

from loopinv import locations as loc, verify
from loopinv.chc import parse_chc
from loopinv.ice import Budget, SearchStopped


EXAMPLE = Path(__file__).resolve().parents[1] / "examples/location_switch.smt2"


def run(text, masks=True):
    p = parse_chc(text)
    answer, stats = loc.attempt(p.loop, masks, Budget(5000))
    if answer:
        p.check_invariant(answer[1])
    return answer, stats


CHAIN = """
(declare-fun A (Int) Bool)
(declare-fun B (Int Int) Bool)
(declare-fun C (Int) Bool)
(assert (A 0))
(assert (forall ((x Int)) (=> (A x) (B x (+ x 1)))))
(assert (forall ((x Int) (y Int)) (=> (B x y) (C (- y x)))))
(assert (=> (C 2) false))"""


class LocalInductionTests(TestCase):
    def test_eliminate_chain_and_restore_intermediate_goals(self):
        answer, stats = run(CHAIN, False)
        self.assertEqual(answer[0], loc.BACKWARD)
        self.assertIn("pc != 1", answer[1])
        self.assertEqual(stats["cutpoints"], 0)
        self.assertGreaterEqual(stats["queries"], 3)

    def test_nondeterministic_successor_is_universally_checked(self):
        # Existence of one safe successor must not hide the error edge.
        bad = CHAIN.replace("(B x (+ x 1))", "(B x (+ x 2))")
        self.assertIsNone(run(bad)[0])
        other = CHAIN + "\n(assert (forall ((x Int)) (=> (A x) (B x (+ x 2)))))"
        self.assertIsNone(run(other)[0])

    def test_false_target_projects_successors_too(self):
        graph = loc.Graph(parse_chc(CHAIN).loop)
        edge = z3.And(graph.x[0] > 0, graph.y[0] == graph.x[0]+2)
        before = graph.wp(edge, z3.BoolVal(False), Budget(1000))
        self.assertIsNone(loc.sat_model(z3.Xor(before, graph.x[0] <= 0), Budget(1000)))

    def test_loop_preserves_a_local_equality(self):
        text = """
        (declare-fun A (Int) Bool)
        (declare-fun B (Int) Bool)
        (assert (A 0))
        (assert (forall ((x Int)) (=> (A x) (B (+ x 2)))))
        (assert (forall ((x Int)) (=> (B x) (A (- x 2)))))
        (assert (=> (B 0) false))"""
        answer, stats = run(text, False)
        self.assertEqual(answer[0], loc.BACKWARD)
        self.assertEqual(stats["cutpoints"], 1)
        self.assertIsNone(run(text.replace("(B 0)", "(B 2)"))[0])

    def test_disconnected_unreachable_location_and_empty_outgoing(self):
        text = """
        (declare-fun A (Int) Bool)
        (declare-fun B (Int) Bool)
        (assert (A 0))
        (assert (forall ((x Int)) (=> (A x) (A (+ x 1)))))
        (assert (=> (B 0) false))"""
        self.assertEqual(run(text, False)[0][0], loc.BACKWARD)

    def test_bad_printed_model_cannot_be_accepted(self):
        p = parse_chc(CHAIN)
        g = loc.Graph(p.loop)
        with self.assertRaisesRegex(SearchStopped, "rejected"):
            g.certificate(dict.fromkeys(g.live, z3.BoolVal(True)), Budget(1000))

    def test_budget_exhaustion_is_not_a_decision(self):
        p = parse_chc(CHAIN)
        self.assertEqual(loc.attempt(p.loop, True, Budget(1)), (None, {}))
        with patch.object(loc.Graph, "compress", side_effect=SearchStopped("expired")):
            result, stats = loc.attempt(p.loop, False, Budget(3000))
            self.assertIsNone(result)
            self.assertEqual(stats["stop"], "expired")


class LocationMaskTests(TestCase):
    def test_disjoint_bits_and_cross_location_implication(self):
        g = loc.Graph(parse_chc(CHAIN).loop)
        learner = loc.LocationMasks(g, Budget(1000))
        a, b = (0, (0, 0)), (1, (0, 0))
        self.assertEqual(learner.rejection(a) & learner.rejection(b), 0)
        learner.refine(None, a)
        learner.refine(b, None)
        self.assertIsNotNone(learner.select(Budget(1000)))
        learner.refine(a, b)
        self.assertIsNone(learner.select(Budget(1000)))

    def test_affine_equality_is_lost_on_an_independent_step(self):
        text = """
        (declare-fun A (Int Int) Bool)
        (assert (A 0 3))
        (assert (forall ((x Int) (y Int)) (=> (A x y) (A (+ x 1) (+ y 7)))))
        (assert (=> (A 1 11) false))"""
        graph = loc.Graph(parse_chc(text).loop)
        column, = loc.affine_columns(graph, Budget(1000))[0]
        self.assertTrue(column.holds((4, 31)))
        self.assertFalse(column.holds((4, 30)))
        self.assertFalse(column.holds((4, 32)))
        self.assertEqual(run(text)[0][0], loc.MASKS)
        other = text + "\n(assert (forall ((x Int) (y Int)) (=> (A x y) (A (+ x 1) (+ y 8)))))"
        graph = loc.Graph(parse_chc(other).loop)
        self.assertEqual(loc.affine_columns(graph, Budget(1000))[0], [])
        self.assertIsNone(run(other)[0])

    def test_integer_bank_learns_inductive_bound(self):
        text = """
        (declare-fun A (Int) Bool)
        (assert (A 0))
        (assert (forall ((x Int)) (=> (A x) (A (+ x 1)))))
        (assert (=> (A (- 1)) false))"""
        self.assertIsNone(run(text, False)[0])
        answer, stats = run(text)
        self.assertEqual(answer[0], loc.MASKS)
        self.assertGreater(stats["mask_samples"], 0)
        self.assertNotIn("pc", answer[1])
        self.assertIsNone(run(text.replace("(- 1)", "2"))[0])

    def test_location_specific_limits(self):
        text = EXAMPLE.read_text()
        self.assertIsNone(run(text, False)[0])
        answer, stats = run(text)
        self.assertEqual(answer[0], loc.MASKS)
        self.assertIn("pc", answer[1])
        self.assertGreater(stats["mask_columns"], 0)

    def test_mixed_single_relation_keeps_original_selection(self):
        p = parse_chc((EXAMPLE.parent / "guarded_switch.smt2").read_text())
        self.assertEqual(loc.attempt(p.loop, True, Budget(2000)), (None, {}))
        r = verify.solve(p.loop, "location-masks")
        self.assertEqual(r["phase"], "ice")
        p.check_invariant(r["invariant"])

    def test_depth_one_error_takes_precedence(self):
        p = parse_chc(EXAMPLE.read_text().replace("(A (- 1))", "(B (- 5))"))
        for mode in verify.LOCATION_PROFILES:
            with patch.object(loc, "attempt", side_effect=AssertionError("unexpected search")):
                r = verify.solve(p.loop, mode)
            self.assertEqual((r["status"], r["depth"]), ("VIOLATED", 1))
            p.check_trace(r["trace"])
