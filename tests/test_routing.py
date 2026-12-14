import json
import random
import subprocess
import sys
import unittest
from itertools import product
from unittest.mock import patch

from loopinv import m42bc, m43, m43_report, routing, scale
from loopinv.adaptive import AdaptiveIceSearch
from loopinv.challenge import verify_proof
from loopinv.ice import Budget, Counterexample, Disjunction, Predicate, SearchStopped
from loopinv.model import parse_loop
from loopinv.routing import StageRouter, covers_history, tight_atoms
from loopinv.synthesis import synthesize


X = Predicate((1, 0), 0)
Y = Predicate((0, 1), 0)
POS = Counterexample("initialization", (0, 1))
NEG = Counterexample("exit", (1, 1))


def consistent(candidate, samples):
    def accepts(point):
        return all(atom.holds(point) for atom in candidate)

    for e in samples:
        if e.phase == "initialization" and not accepts(e.state):
            return False
        if e.phase == "exit" and accepts(e.state):
            return False
        if e.next_state is not None and accepts(e.state) and not accepts(e.next_state):
            return False
    return True


class RoutingTests(unittest.TestCase):
    def test_mask_decision_matches_exhaustive_ice_with_shared_arms_and_cycles(self):
        entry = (X, Y)
        post = (Y, Predicate((1, 0), 1, equality=True))
        pool = [X, Y, post[1]]
        all_atoms = pool + [Disjunction(a, b) for a in entry for b in post if a != b]
        candidates = [[a for a, use in zip(all_atoms, flags) if use]
                      for flags in product((False, True), repeat=len(all_atoms))]
        rng = random.Random(43)
        points = list(product(range(3), repeat=2))
        samples = [Counterexample(k, p) for p in points for k in ("initialization", "exit")]
        samples += [Counterexample("preservation", p, q) for p in points for q in points]
        budget = Budget(10000)
        for _ in range(120):
            data = rng.sample(samples, 10) + [POS, NEG]
            expected = any(consistent(c, data) for c in candidates)
            self.assertEqual(covers_history(pool, entry, post, data, budget), expected)

    def test_implications_reach_fixed_point_before_skip(self):
        data = [Counterexample("preservation", (1, 0), NEG.state),
                Counterexample("preservation", POS.state, (1, 0)), POS, NEG]
        self.assertFalse(covers_history([X, Y], (X,), (Y,), data, Budget(1000)))
        self.assertTrue(covers_history([X, Y], (X,), (Y,), data[1:], Budget(1000)))

    def test_tight_parallel_bounds_keep_equalities_and_negations(self):
        loose = Predicate(X.coefficients, 4)
        lower = Predicate(X.coefficients, 1, negated=True)
        strong = Predicate(X.coefficients, 2, negated=True)
        eq = Predicate(X.coefficients, 4, equality=True)
        self.assertEqual(set(tight_atoms((loose, lower, X, eq, strong))), {X, eq, strong})

    def test_small_pool_obeys_shared_history_and_falls_back(self):
        search = AdaptiveIceSearch([X, Y], (X,), (Y,), 1)
        route = StageRouter("compact")
        budget = Budget(1000)
        for e in [NEG] + [POS] * 6:
            search.refine(e)
        self.assertIsNone(route.probe(search, budget))
        search.refine(POS)
        self.assertEqual(route.probe(search, budget), (Disjunction(Y, X),))
        # A new negative at (1, 0) refutes the disjunction but X still works.
        search.refine(Counterexample("exit", (1, 0)))
        self.assertIsNone(route.probe(search, budget))
        self.assertEqual(route.fallback, "no-match")
        self.assertFalse(route.probing)
        self.assertEqual(search.select(budget), (X,))
        self.assertEqual(len(search.history), 9)

    def test_clause_and_pair_caps_do_not_remove_original_candidates(self):
        search = AdaptiveIceSearch([X, Y], (X,), (Y,), 0)
        for e in [NEG] + [POS] * 7:
            search.refine(e)
        budget = Budget(1000)
        self.assertIsNone(StageRouter("adaptive").probe(search, budget))
        search.limit = 1
        with patch.object(routing, "MASK_PAIRS", 0), patch.object(routing, "PROBE_PAIRS", 0):
            route = StageRouter("adaptive")
            self.assertIsNone(route.probe(search, budget))
            self.assertFalse(route.skip_remaining(search, budget))
            self.assertEqual(route.checks, 0)
        self.assertEqual(search.select(budget), (X,))

    def test_disjunction_only_separator_blocks_skip(self):
        search = AdaptiveIceSearch([X, Y], (X,), (Y,), 1)
        budget = Budget(1000)
        route = StageRouter("skip")
        for e in [NEG, POS, Counterexample("initialization", (1, 0))]:
            search.refine(e)
        self.assertFalse(route.skip_remaining(search, budget))
        self.assertEqual(search.select(budget), (Disjunction(Y, X),))
        self.assertEqual(route.checks, 1)

    def test_expired_budget_propagates(self):
        with self.assertRaises(SearchStopped):
            covers_history([X], (X,), (Y,), [POS], Budget(0))

    def test_probe_round_cap_and_repeated_skip_checks(self):
        search = AdaptiveIceSearch([X, Y], (X,), (Y,), 1)
        budget = Budget(1000)
        for e in [NEG] + [POS] * 7:
            search.refine(e)
        route = StageRouter("adaptive")
        with patch.object(routing, "PROBE_ROUNDS", 1):
            self.assertIsNotNone(route.probe(search, budget))
            search.refine(Counterexample("exit", (1, 0)))
            self.assertIsNone(route.probe(search, budget))
            self.assertEqual(route.fallback, "round-cap")
        for _ in range(2):
            self.assertFalse(route.skip_remaining(search, budget))
        self.assertEqual(route.checks, 1)
        search.refine(Counterexample("initialization", (1, 2)))
        self.assertTrue(route.skip_remaining(search, budget))
        self.assertEqual(route.checks, 2)

    def test_compact_candidate_must_still_pass_verification(self):
        loop = parse_loop(scale.scale_spec(4, 1))
        with patch.object(StageRouter, "probe", return_value=()):
            result = synthesize(loop, mode="adaptive-linear", stage_policy="adaptive", max_rounds=3)
        self.assertEqual(result.status, "UNKNOWN")
        self.assertFalse(result.checks)
        self.assertEqual(result.adaptive["negative"], 3)

    def test_compact_width_and_round_limits(self):
        loop = parse_loop(scale.scale_spec(64, 3))
        result = synthesize(loop, mode="adaptive-linear", stage_policy="compact", max_rounds=16)
        self.assertEqual(result.status, "PROVED")
        self.assertTrue(result.linear["routing"]["last_probe"])
        self.assertEqual(len(result.invariant), 3)
        verify_proof(loop, " and ".join(a.display(loop.names) for a in result.invariant))
        capped = synthesize(loop, mode="adaptive-linear", stage_policy="adaptive", max_rounds=8)
        self.assertEqual(capped.status, "UNKNOWN")
        self.assertEqual(capped.rounds, 8)
        self.assertFalse(capped.checks)

    def test_cli_skip_enters_linear_and_exports_verified_invariant(self):
        data = json.loads(subprocess.check_output([
            sys.executable, "-m", "loopinv", "examples/linear_counter.json",
            "--mode", "adaptive-linear", "--stage-policy", "skip", "--linear-budget", "staged"]))
        self.assertEqual(data["status"], "PROVED")
        route = data["linear"]["routing"]
        self.assertEqual(route["probes"], 0)
        self.assertGreater(route["skipped"], 0)
        self.assertEqual(data["linear"]["prior_expansions"] + route["skipped"], 3)
        self.assertTrue(data["schedule"]["entered"])
        verify_proof(parse_loop(m42bc.noise_spec(3, 2)), " and ".join(data["invariant"]))

    def test_policies_do_not_assert_invalid_post_or_bypass_limits(self):
        loop = parse_loop(dict(m42bc.noise_spec(3, 2), post="y >= 4*n"))
        for policy in routing.POLICIES:
            result = synthesize(loop, mode="adaptive-linear", stage_policy=policy)
            self.assertEqual(result.status, "UNKNOWN")
            self.assertFalse(result.checks)
        limited = synthesize(parse_loop(m42bc.noise_spec(3, 2)), mode="adaptive-linear",
                             stage_policy="adaptive", max_linear=0)
        self.assertEqual(limited.status, "UNKNOWN")
        self.assertEqual(limited.linear["routing"]["checks"], 0)

    def test_default_unchanged_and_invalid_policy_rejected(self):
        loop = parse_loop(scale.scale_spec(4, 1))
        self.assertNotIn("routing", synthesize(loop, mode="adaptive-linear").linear)
        with self.assertRaises(ValueError):
            synthesize(loop, mode="adaptive", stage_policy="skip")
        with self.assertRaises(ValueError):
            synthesize(loop, mode="adaptive-linear", stage_policy="invalid")

    def test_routing_audit_rejects_inconsistent_events(self):
        item = next(m42bc.scale_inputs())
        row = m43.evaluate((item, "adaptive"))
        self.assertEqual(row["status"], "CONSISTENT")
        m43_report.validate_route(row)
        stats = json.loads(row["routing"])
        for change in (dict(probes=10), dict(policy="skip"), dict(skipped=1), dict(routing_ms=-1)):
            with self.assertRaises(ValueError):
                m43_report.validate_route(dict(row, routing=json.dumps(dict(stats, **change))))
