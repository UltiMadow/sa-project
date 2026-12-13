import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import z3

from loopinv.adaptive import AdaptiveIceSearch, SymbolicClause
from loopinv.ice import Budget, Counterexample, Disjunction, Predicate, SearchStopped
from loopinv.model import parse_loop
from loopinv.shear import Shear, generate_verified
from loopinv.synthesis import restricted_disjunctions, synthesize


# Before the first iteration y and z are both arbitrary. Each needs its own exit bound.
TWO_BOUNDS = {
    "variables": ["x", "y", "z"],
    "pre": "x == 0",
    "guard": "x < 2",
    "branches": [{"updates": {"x": "x + 1", "y": "0", "z": "0"}}],
    "post": "y <= 0 and z <= 0",
}
ONE_BOUND = dict(TWO_BOUNDS, pre="x == 0 and z >= 0", post="y <= 0 and z >= 0")


class AdaptiveTests(unittest.TestCase):
    def test_conjunction_needs_no_expansion(self):
        loop = parse_loop(dict(TWO_BOUNDS, pre="x == 0 and y <= 0 and z <= 0"))
        with patch("loopinv.adaptive.SymbolicClause", side_effect=AssertionError):
            result = synthesize(loop, mode="adaptive")
        self.assertEqual(result.status, "PROVED")
        self.assertEqual(result.adaptive["expansions"], 0)
        self.assertEqual(result.adaptive["selectors"], 0)
        self.assertEqual(result.adaptive["replayed_examples"], 0)
        self.assertNotIn("disjunctive", result.candidate_counts)

    def test_combines_an_atom_and_a_symbolic_clause_with_no_product(self):
        pair = generate_verified(ONE_BOUND, Shear("x", "y", 3, "s"))
        with patch("loopinv.synthesis.restricted_disjunctions", side_effect=AssertionError):
            for loop in (pair.original, pair.variant):
                with self.subTest(loop=loop.names):
                    result = synthesize(loop, mode="adaptive", max_disjunctions=1)
                    self.assertEqual(result.status, "PROVED")
                    self.assertEqual(result.adaptive["expansions"], 1)
                    self.assertTrue(any(isinstance(item, Predicate) for item in result.invariant))
                    self.assertTrue(any(isinstance(item, Disjunction) for item in result.invariant))
                    self.assertEqual(len(result.checks), 3)
                    for check in result.checks.values():
                        solver = z3.Solver()
                        solver.add(check)
                        self.assertEqual(solver.check(), z3.unsat)

    def test_replay_across_two_expansions_and_configurable_limit(self):
        loop = parse_loop(TWO_BOUNDS)
        for limit in (0, 1):
            result = synthesize(loop, mode="adaptive", max_disjunctions=limit)
            self.assertEqual(result.status, "UNKNOWN")
            self.assertEqual(result.reason, "adaptive disjunction limit reached")
            self.assertEqual(result.adaptive["expansions"], limit)
            self.assertFalse(result.checks)
        result = synthesize(loop, mode="adaptive")
        self.assertEqual(result.status, "PROVED")
        self.assertEqual(sum(isinstance(c, Disjunction) for c in result.invariant), 2)
        stats = result.adaptive
        self.assertEqual(stats["expansions"], 2)
        self.assertEqual(stats["selectors"], 2 * (3 + 2))
        self.assertGreater(stats["replayed_examples"], 0)
        self.assertEqual(stats["positive"] + stats["negative"] + stats["implications"],
                         result.rounds - 1)
        self.assertEqual(result.queries["selection"], result.rounds + 2)

    def test_history_tracks_all_three_kinds_without_copying_replays(self):
        p, q = Predicate((1, 0), 0), Predicate((0, 1), 0)
        search = AdaptiveIceSearch([p, q], (p,), (q,), 1)
        examples = [
            Counterexample("initialization", (0, 1)),
            Counterexample("preservation", (0, 1), (1, 0)),
            Counterexample("exit", (1, 1)),
        ]
        for example in examples:
            search.refine(example)
        candidate = search.select(Budget(2000))
        self.assertEqual(candidate, (Disjunction(q, p),))
        self.assertEqual(search.history, examples)
        self.assertEqual(search.statistics(), {
            "positive": 1, "negative": 1, "implications": 1, "replayed_examples": 3,
            "expansions": 1, "selectors": 2,
        })

    def test_conflicting_implication_chain_cannot_be_fixed_by_more_clauses(self):
        p, q = Predicate((1,), 0), Predicate((-1,), -2)
        search = AdaptiveIceSearch([p, q], (p,), (q,), 3)
        for example in (
            Counterexample("initialization", (0,)),
            Counterexample("preservation", (1,), (2,)),
            Counterexample("preservation", (0,), (1,)),
            Counterexample("preservation", (1,), (0,)),
            Counterexample("exit", (2,)),
        ):
            search.refine(example)
        with self.assertRaisesRegex(SearchStopped, "conflicting ICE examples"):
            search.select(Budget(2000))
        self.assertEqual(search.statistics()["expansions"], 0)

    def test_symbolic_choices_match_static_clauses_for_overlapping_sources(self):
        a, b, c, d = (Predicate((1,), n) for n in range(4))
        entry, post = (a, b, c), (c, b, d)
        clause = SymbolicClause(0, entry, post)
        solver = z3.Optimize()
        clause.constrain(solver)
        found = set()
        while solver.check() == z3.sat:
            model = solver.model()
            concrete = clause.decode(model)
            self.assertNotIn(concrete, found)
            found.add(concrete)
            selected = [choice for side in (clause.left, clause.right)
                        for choice in side.values() if z3.is_true(model.eval(choice))]
            self.assertEqual(len(selected), 2)
            solver.add(z3.Not(z3.And(*selected)))
        self.assertEqual(found, set(restricted_disjunctions(entry, post, Budget(2000))))

    def test_large_symbolic_pool_has_one_selector_per_arm(self):
        # These samples uniquely require x <= 0 OR y <= 0 among 64 * 64 pairs.
        entry = tuple(Predicate((1, 0), -i) for i in range(64))
        post = tuple(Predicate((0, 1), -i) for i in range(64))
        search = AdaptiveIceSearch(list(entry + post), entry, post, 1)
        search.refine(Counterexample("initialization", (0, 1)))
        search.refine(Counterexample("preservation", (0, 1), (1, 0)))
        search.refine(Counterexample("exit", (1, 1)))
        candidate = search.select(Budget(5000))
        self.assertEqual(candidate, (Disjunction(post[0], entry[0]),))
        self.assertEqual(search.available, 4096)
        self.assertEqual(search.statistics()["selectors"], 128)
        self.assertEqual(len(search.clauses), 1)

    def test_no_available_pair_and_no_verification_of_false_assertion(self):
        loop = parse_loop(dict(TWO_BOUNDS, post="False"))
        result = synthesize(loop, mode="adaptive")
        self.assertEqual(result.status, "UNKNOWN")
        self.assertEqual(result.adaptive["expansions"], 0)
        self.assertFalse(result.checks)
        invalid = parse_loop(dict(TWO_BOUNDS, guard="x < 0"))
        self.assertEqual(synthesize(invalid, mode="adaptive").status, "UNKNOWN")

    def test_round_limit_and_timeout_do_not_trigger_expansion(self):
        loop = parse_loop(TWO_BOUNDS)
        result = synthesize(loop, mode="adaptive", max_rounds=1)
        self.assertEqual(result.reason, "candidate round budget exhausted")
        self.assertEqual(result.adaptive["expansions"], 0)
        with patch("loopinv.ice.IceSearch.select", side_effect=SearchStopped("time budget exhausted")):
            result = synthesize(loop, mode="adaptive")
        self.assertEqual(result.status, "UNKNOWN")
        self.assertEqual(result.adaptive["expansions"], 0)
        with self.assertRaisesRegex(ValueError, "nonnegative"):
            synthesize(loop, mode="adaptive", max_disjunctions=-1)
        with self.assertRaisesRegex(ValueError, "requires"):
            synthesize(loop, mode="adaptive", search="enumerate")

    def test_cli_exports_only_concrete_proof_obligations(self):
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "two_bounds.json"
            source.write_text(json.dumps(TWO_BOUNDS), encoding="utf-8")
            run = subprocess.run(
                [sys.executable, "-m", "loopinv", str(source), "--mode", "adaptive",
                 "--max-disjunctions", "2", "--proof-dir", directory],
                cwd=Path(__file__).resolve().parents[1], check=True, capture_output=True,
                text=True, timeout=15)
            result = json.loads(run.stdout)
            self.assertEqual(result["adaptive"]["expansions"], 2)
            self.assertEqual(len(result["proof_files"]), 3)
            for path in result["proof_files"].values():
                solver = z3.Solver()
                solver.from_file(path)
                self.assertEqual(solver.check(), z3.unsat)
                self.assertNotIn("entry_0_", solver.sexpr())
                self.assertNotIn("exit_0_", solver.sexpr())


if __name__ == "__main__":
    unittest.main()
