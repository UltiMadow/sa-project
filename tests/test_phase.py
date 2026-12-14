import json
import subprocess
import sys
import tempfile
import unittest
from collections import Counter
from pathlib import Path
from types import SimpleNamespace

import z3

from loopinv import m5, m5_report, synthetic_modular
from loopinv.challenge import verify_proof
from loopinv.congruence import Congruence
from loopinv.ice import Budget, Counterexample, Disjunction, Predicate, SearchStopped
from loopinv.linear import LinearIceSearch, branch_arms
from loopinv.model import parse_loop
from loopinv.phase import PhaseGuide, phase_skips
from loopinv.synthesis import fixed_predicates, synthesize


EXAMPLE = Path(__file__).resolve().parents[1] / "examples/phase_modular_counter.json"


def phase(m=5):
    return synthetic_modular.make_case("phase", m)[0]


def run(spec, **options):
    return synthesize(parse_loop(spec), mode="adaptive-linear", modular="gcd-phase",
                      property_candidates="both-fresh", stage_policy="adaptive", **options)


def history():
    # Only -4 is known reachable. The crossing target is a proposal, not a label.
    return [Counterexample("initialization", (-4,)),
            Counterexample("preservation", (16,), (17,)),
            Counterexample("preservation", (17,), (22,)),
            Counterexample("preservation", (128,), (133,)),
            Counterexample("exit", (133,))]


def discover(data, examples, pool=()):
    search = SimpleNamespace(loop=parse_loop(data), history=examples, pool=list(pool))
    guide = PhaseGuide()
    atoms = guide.discover(search, branch_arms(search.loop), Budget(2000))
    return atoms, guide.stats


class PhaseTests(unittest.TestCase):
    def test_crossing_sets_residue_and_only_internal_steps_set_period(self):
        examples = history()
        atoms, stats = discover(phase(), examples)
        self.assertEqual(examples, history())
        self.assertEqual(atoms, [Disjunction(Predicate((1,), 16), Congruence((1,), 5, 2))])
        info = stats["atoms"][0]
        self.assertEqual((info["origin"], info["source"], info["motion_gcd"]), ((17,), "crossing", 5))
        self.assertTrue(atoms[0].holds((-4,)))
        self.assertTrue(atoms[0].holds((16,)))
        self.assertTrue(atoms[0].holds((17,)))
        self.assertFalse(atoms[0].holds((18,)))
        self.assertGreaterEqual(stats["queries"], 1)

    def test_no_observed_crossing_uses_symbolic_entry_hint(self):
        examples = history()
        examples.pop(1)
        atoms, stats = discover(phase(), examples)
        self.assertEqual(len(atoms), 1)
        self.assertEqual(stats["atoms"][0]["source"], "model")
        self.assertGreaterEqual(stats["queries"], 2)
        examples.append(Counterexample("initialization", (17,)))
        _, stats = discover(dict(phase(), pre="x == -4 or x == 17"), examples)
        self.assertEqual(stats["atoms"][0]["source"], "positive")

    def test_unseen_crossing_and_initialization_violations_are_filtered(self):
        extra = dict(when="x == 16", updates={"x": "x+2"})
        for data in (dict(phase(), branches=phase()["branches"] + [extra]),
                     dict(phase(), pre="x == -4 or x == 18")):
            atoms, stats = discover(data, history())
            self.assertGreater(stats["proposed"], 0)
            self.assertGreater(stats["queries"], 0)
            self.assertEqual(atoms, [])

    def test_region_normalization_and_implicit_else(self):
        arms = branch_arms(parse_loop(phase()))
        self.assertEqual(set(phase_skips(arms[:1])), {Predicate((1,), 16), Predicate((-1,), -17)})
        self.assertEqual(len(phase_skips(arms)), 2)
        self.assertEqual(len(phase_skips([Predicate((1,), 3, True)])), 2)

    def test_projection_across_two_variables(self):
        spec = dict(variables=["x", "y"], pre="x == y", guard="x-y < 32", post="x-y == 32",
                    branches=[dict(when="x-y < 17", updates={"x": "x+2", "y": "y+1"}),
                              dict(when="x-y >= 17", updates={"x": "x+6", "y": "y+1"})])
        examples = [Counterexample("initialization", (0, 0)),
                    Counterexample("preservation", (32, 16), (34, 17)),
                    Counterexample("preservation", (34, 17), (40, 18)),
                    Counterexample("exit", (50, 17))]
        # As in the learner, x-y comes from the initial difference-bound predicates.
        atoms, _ = discover(spec, examples, fixed_predicates(parse_loop(spec), Budget(1000)))
        self.assertIn(Disjunction(Predicate((1, -1), 16), Congruence((1, -1), 5, 2)), atoms)
        verify_proof(parse_loop(spec), "x-y <= 32 and (x-y <= 16 or (x-y) % 5 == 2)")

    def test_motion_and_history_filters(self):
        atoms, stats = discover(phase(), history() + [Counterexample("exit", (137,))])
        self.assertFalse(atoms)
        self.assertTrue(stats["incompatible"])
        self.assertEqual(stats["queries"], 0)
        data = dict(variables=["x", "b"], pre="x == 0 and b == 0", guard="x < 10", post="x == 10",
                    branches=[dict(when="b == 0", updates={"x": "x+5"}),
                              dict(when="b != 0", updates={"x": "x+1"})])
        _, stats = discover(data, [Counterexample("initialization", (0, 0)),
                                   Counterexample("preservation", (0, 0), (5, 0)),
                                   Counterexample("exit", (11, 0))])
        self.assertEqual(stats["regions"], 0)

    def test_phase_suite_and_certificate_ablation(self):
        for m in synthetic_modular.PERIODS:
            with self.subTest(m=m):
                data = phase(m)
                result = run(data)
                self.assertEqual(result.status, "PROVED")
                self.assertGreater(result.candidate_counts["conditional"], 0)
                self.assertGreater(result.adaptive["replayed_examples"], 0)
                loop = parse_loop(data)
                proof = " and ".join(c.display(loop.names) for c in result.invariant)
                verify_proof(loop, proof)
                self.assertEqual(m5_report.check_without_modular(loop, proof), "sat")

    def test_limit_budget_and_no_unnecessary_expansion(self):
        off = run(phase(), max_disjunctions=0, max_linear=0)
        self.assertNotIn("phase", off.linear["modular"])
        self.assertEqual(off.status, "UNKNOWN")
        easy = run(synthetic_modular.make_case("stride", 5)[0])
        self.assertEqual(easy.status, "PROVED")
        self.assertFalse(easy.linear["modular"]["phase"]["tried"])
        with self.assertRaises(SearchStopped):
            PhaseGuide().discover(None, (), Budget(0))

    def test_conditional_atoms_share_the_clause_limit(self):
        pool = [Disjunction(Predicate((1,), 16), Congruence((1,), m, 17 % m)) for m in (2, 4)]
        search = LinearIceSearch(pool, (), (), 1, parse_loop(phase(4)), 0, 32)
        search.phase_choices = search.choices[:]
        search.rebuild(Budget(1000))
        search.optimizer.add(*search.choices)
        self.assertEqual(search.optimizer.check(), z3.unsat)

    def test_wrong_exit_is_not_proved(self):
        # The true last state is 132, exceeding the changed boundary.
        result = run(dict(phase(), guard="x < 131", post="x == 131"), max_linear=0)
        self.assertEqual(result.status, "UNKNOWN")

    def test_recheck_rejects_forged_conditional_metadata(self):
        item = next(i for i in m5.synthetic_inputs() if i.name == "phase_5")
        row = m5.evaluate((item, "gcd-phase"))
        loop = parse_loop(item.spec)
        counts = Counter()
        m5_report.validate(loop, row, counts)
        self.assertEqual(counts["without_conditional_sat"], 1)
        for k, v in [("origin", [18]), ("skip", "x <= 20"), ("motion_gcd", 1)]:
            stats = json.loads(row["modular"])
            stats["phase"]["atoms"][0][k] = v
            with self.assertRaises(ValueError):
                m5_report.validate(loop, dict(row, modular=json.dumps(stats)), Counter())

    def test_cli_exports_conditional_certificate(self):
        self.assertEqual(json.loads(EXAMPLE.read_text(encoding="utf-8")), phase())
        with tempfile.TemporaryDirectory() as folder:
            raw = subprocess.check_output([sys.executable, "-m", "loopinv", str(EXAMPLE),
                                           "--mode", "adaptive-linear", "--modular", "gcd-phase",
                                           "--property-candidates", "both-fresh", "--proof-dir", folder])
            result = json.loads(raw)
            self.assertEqual(result["status"], "PROVED")
            self.assertIn("(x <= 16 or (x) % 5 == 2)", result["invariant"])
            self.assertEqual(len(result["proof_files"]), 3)
            for filename in result["proof_files"].values():
                solver = z3.Solver()
                solver.from_file(filename)
                self.assertEqual(solver.check(), z3.unsat)
