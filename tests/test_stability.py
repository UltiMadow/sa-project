"""Regression tests for incremental ICE and location certificate scheduling."""

import ast
from pathlib import Path
from random import Random
from unittest import TestCase
from unittest.mock import patch

import z3

from loopinv import locations, verify
from loopinv.chc import load_chc, parse_chc
from loopinv.guarded import GuardedSearch
from loopinv.ice import Budget, Counterexample, Predicate, SearchStopped
from loopinv.relational import _syntax
from loopinv.stability import GrowingSearch, IncrementalChecks

ROOT = Path(__file__).resolve().parents[1]/"examples"


class ClosureTests(TestCase):
    def test_opens_old_edges_after_a_new_positive(self):
        # Initially both columns can reject their own edge source. Adding a
        # positive deletes one, which enables a previously dormant implication.
        bank = GrowingSearch(load_chc(ROOT/"pair_flags.smt2").loop, (), Budget(1000))
        bank.edges = [(1, 2)]
        bank.negatives = [2]
        self.assertIsNotNone(bank.fit(2, Budget(1000)))
        bank.positives.append(1)
        self.assertIsNone(bank.fit(2, Budget(1000)))
        bank.edges.append((0, 3))
        self.assertIsNone(bank.fit(2, Budget(1000)))

    def test_all_prefixes_agree_with_full_recomputation(self):
        rng = Random(203)
        loop = load_chc(ROOT/"pair_flags.smt2").loop
        budget = Budget(5000)

        def point():
            return rng.randrange(2), rng.randrange(2), rng.randrange(-5, 6)

        for _ in range(12):
            cached = GrowingSearch(loop, (), budget)
            original = GuardedSearch(loop, (), budget)
            history = []
            for _ in range(24):
                phase = rng.choice(("exit", "initialization", "preservation", "preservation"))
                history.append(Counterexample(phase, point(), point() if phase == "preservation" else None))
                for bank in (cached, original):
                    bank.observe(history, budget)
                for size in original.levels:
                    self.assertEqual(cached.fit(size, budget), original.fit(size, budget))

    def test_solver_scopes_and_all_three_witnesses(self):
        p = parse_chc("""
        (declare-fun R (Int) Bool)
        (assert (R 0))
        (assert (forall ((x Int)) (=> (R x) (R (- x 1)))))
        (assert (=> (R 1) false))""")
        checks = IncrementalChecks(p.loop)
        valid = (Predicate((1,), 0),)
        budget = Budget(2000)
        for hypothesis, phase in (((Predicate((1,), -1),), "initialization"),
                                  ((Predicate((1,), 0, True),), "preservation"), ((), "exit")):
            ce = checks.verify(hypothesis, budget)
            self.assertEqual(ce.phase, phase)
            self.assertEqual(ce.next_state is not None, phase == "preservation")
            self.assertIsNone(checks.verify(valid, budget))
        late = Budget(1)
        late.deadline = 0
        with self.assertRaises(SearchStopped):
            checks.verify(valid, late)
        self.assertTrue(all(s.num_scopes() == 0 for s in checks.solvers))
        self.assertEqual(budget.queries["verification"], 15)


class CertificateTests(TestCase):
    def test_reversed_modulus_in_reconstructed_location(self):
        p = parse_chc("""
        (declare-fun R (Int) Bool)
        (assert (R 1))
        (assert (forall ((x Int)) (=> (R x) (R (+ x 2)))))
        (assert (=> (R 0) false))""")
        graph = locations.Graph(p.loop)
        x = graph.x[0]
        for term in (z3.IntVal(0) == (1+x) % 2, x % 2 == 1):
            with self.assertRaises(ValueError):
                graph.certificate({0: term}, Budget(2000))
            text = graph.certificate({0: term}, Budget(2000), congruences=True)
            self.assertIn("% 2", text)
            p.check_invariant(text)
        with self.assertRaises(SearchStopped):
            graph.certificate({0: x % 2 == 0}, Budget(2000), congruences=True)

    def test_modular_export_rejects_noncanonical_terms(self):
        x, y = z3.Ints("x y")
        for term in (x % 1 == 0, x % y == 1, x % 2 == 2, x % 2 == -1, x % 2 <= 1):
            with self.assertRaises(ValueError):
                _syntax(term, {x,y}, congruences=True)
        tree = _syntax(z3.Not(z3.IntVal(1) == x % 3), {x}, congruences=True)
        self.assertEqual(ast.unparse(tree), "not x % 3 == 1")

    def test_only_obtained_candidates_can_borrow_mask_time(self):
        loop = load_chc(ROOT/"location_switch.smt2").loop
        for stable in (False, True):
            deadlines = []
            wall = Budget(10000)

            def find(budget, stats):
                deadlines.append(budget.deadline)
                return {}

            def certify(inv, budget, **kwargs):
                deadlines.append(budget.deadline)
                return "True"

            with patch.object(locations.Graph, "backward", side_effect=find), \
                    patch.object(locations.Graph, "certificate", side_effect=certify):
                locations.attempt(loop, True, wall, stable=stable)
            self.assertEqual(deadlines[1] > deadlines[0], stable)
            self.assertLessEqual(deadlines[1], wall.deadline)
            self.assertLessEqual(deadlines[1]-deadlines[0], 2.51)

    def test_mask_extension_respects_search_and_certificate_time(self):
        class Mask:
            graph = None
            teacher = None

            def select(self, budget):
                return {}

            def refine(self, *args):
                pass

        for elastic, remaining, expected in ((False, 2000, 128), (True, 80, 128), (True, 2000, 192)):
            stats = dict(mask_rounds=0, mask_samples=0)
            with patch.object(locations, "violation", return_value=(1, 2)):
                result = locations.LocationMasks.learn(Mask(), Budget(remaining), stats, elastic=elastic)
            self.assertIsNone(result)
            self.assertEqual(stats["mask_rounds"], expected)
            self.assertEqual(stats.get("extra_mask_rounds", 0), expected-128)

    def test_solution_in_extra_round(self):
        from unittest.mock import Mock
        stats = dict(mask_rounds=0, mask_samples=0)
        mask = Mock()
        mask.select.return_value = {0: z3.BoolVal(True)}
        with patch.object(locations, "violation", side_effect=[(1, 2)]*129+[None]):
            result = locations.LocationMasks.learn(mask, Budget(2000), stats, elastic=True)
        self.assertTrue(z3.is_true(result[0]))
        self.assertEqual(stats["mask_samples"], 129)
        self.assertEqual(stats["extra_mask_rounds"], 2)

    def test_stable_profile_preserves_refutation(self):
        program = parse_chc((ROOT/"guarded_regions.smt2").read_text().replace(
            "(R true x 0 true)", "(R true x 1 true)"))
        result = verify.solve(program.loop, "stable-or")
        self.assertEqual(result["status"], "VIOLATED")
        program.check_trace(result["trace"])
