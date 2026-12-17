"""Check the finite language, ranking, budgets and raw Horn replays."""

from itertools import combinations, product
from pathlib import Path
from random import Random
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

import z3

from loopinv import disjunctions, ranked, verify
from loopinv.chc import load_chc, parse_chc
from loopinv.ice import Budget, Counterexample, SearchStopped

REGIONS = Path(__file__).resolve().parents[1]/"examples/guarded_regions.smt2"


class BoundTests(TestCase):
    def test_frontier_equivalent_to_every_consistent_clause(self):
        # A code of 2 means that neither of the two cuts holds.
        points = list(product(range(3), repeat=3))
        atoms = range(6)
        language = [(i,) for i in atoms] + list(combinations(atoms, 2))

        def holds(clause, point):
            return any(point[i//2] <= i % 2 for i in clause)

        rng = Random(96)
        for _ in range(100):
            samples = rng.sample(points, rng.randint(1, len(points)))
            compact = ranked.strongest(samples, 3, 2)
            explicit = [c for c in language if all(holds(c, p) for p in samples)]
            for p in points:
                self.assertEqual(all(holds(c, p) for c in explicit), all(holds(c, p) for c in compact))
        self.assertEqual(ranked.strongest([], 3, 2), {()})

    def test_history_breaks_ties_and_retains_spare_slots(self):
        x, y = ([z3.Int(f"{name}{i}") for i in range(12)] for name in ("x", "y"))
        loop = SimpleNamespace(state=x, next_state=y, bool_slots=(0, 1),
                               transition=z3.And(*(b == a+1 for a,b in zip(x,y))))
        p, q = (0,)*12, (0, 1)+(0,)*9+(2,)
        edges = [Counterexample("preservation", p, q)]
        labels = [Counterexample("initialization", p), Counterexample("exit", q)]
        for history in (edges, labels):
            self.assertEqual(ranked.directions(loop, history, False)[:2], ([0], list(range(2,10))))
            bits, columns, copies = ranked.directions(loop, history, True)
            self.assertEqual((bits, columns[0]), ([1], 11))
            self.assertEqual((len(columns),len(copies)), (8,8))
            self.assertNotIn(11, copies)

    def test_budget_exhaustion_is_inconclusive(self):
        wall = Budget(1)
        wall.deadline = 0
        stats = {}
        self.assertIsNone(ranked.attempt(load_chc(REGIONS).loop, (), True, wall, stats))
        self.assertIn("time budget", stats["stop"])

    def test_b_never_invokes_new_phase(self):
        first = SimpleNamespace(history=(), guard_basis=((), ()))
        with patch.object(ranked, "attempt", side_effect=AssertionError("unexpected focus")), \
                patch.object(disjunctions, "learn", return_value=None):
            _, stats, _ = disjunctions.attempt(load_chc(REGIONS).loop, first, True, Budget(2000))
            self.assertNotIn("focus", stats)


class IntegrationTests(TestCase):
    def test_both_profiles_prove_guarded_disjunction(self):
        for mode in verify.RANK_PROFILES:
            program = load_chc(REGIONS)
            answer = verify.solve(program.loop, mode)
            self.assertEqual(answer["reason"], ranked.REASON)
            self.assertEqual(answer["pair_stats"]["focus"]["guard"], 0)
            self.assertGreater(answer["queries"], 0)
            program.check_invariant(answer["invariant"])
            with self.assertRaises(ValueError):
                program.check_invariant("x3 == 1")

    def test_gate_switch_requires_restart_without_guard(self):
        # Both initial regions now have one nonpositive coordinate, but a
        # state with b=0 can switch on. A guarded bound alone cannot suffice.
        s = REGIONS.read_text().replace("(R false x y true)", "(R false x 0 true)")
        p = parse_chc(s.replace("(R b (- x 1)", "(R (not b) (- x 1)"))
        stats = {}
        answer = ranked.attempt(p.loop, (), True, Budget(3000), stats)
        self.assertEqual(stats["trials"], 2)
        self.assertIsNone(stats["guard"])
        p.check_invariant(answer[1])

    def test_unsafe_mutation_and_trace(self):
        p = parse_chc(REGIONS.read_text().replace("(R true x 0 true)", "(R true x 1 true)"))
        self.assertIsNone(ranked.attempt(p.loop, (), True, Budget(3000), {}))
        for method in verify.RANK_PROFILES:
            answer = verify.solve(p.loop, method)
            self.assertEqual(answer["status"], "VIOLATED")
            p.check_trace(answer["trace"])

    def test_serialized_candidate_needs_all_conditions(self):
        loop = load_chc(REGIONS).loop
        for candidate in (z3.BoolVal(False), ranked.property_hint(loop), z3.BoolVal(True)):
            with self.assertRaises(SearchStopped):
                ranked.certificate(loop, candidate, Budget(2000))
