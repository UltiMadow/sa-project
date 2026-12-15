import json
import subprocess
import sys
import tempfile
import unittest
from collections import Counter
from pathlib import Path
from types import SimpleNamespace

import z3

from loopinv import affine, m6, m6_report, m41
from loopinv.affine_proof import explain
from loopinv.challenge import verify_proof, witness
from loopinv.ice import Budget, Counterexample, Predicate, SearchStopped
from loopinv.model import parse_loop, read_spec
from loopinv.shear import Shear, generate_verified
from loopinv.synthesis import synthesize


EXAMPLES = Path(__file__).resolve().parents[1] / "examples"


def example(name):
    return read_spec(EXAMPLES / f"affine_{name}.json")


def trial(spec, mode="both", **kwargs):
    return synthesize(parse_loop(spec), mode="adaptive-linear", stage_policy="adaptive",
                      property_candidates="both-fresh", modular="gcd-phase", affine=mode, **kwargs)


def normals(loop, mode, positive):
    return {atom for atom, _, _ in affine.proposals(loop, mode, positive, Budget(1000))}


class AffineTests(unittest.TestCase):
    def test_affine_displacement_uses_simultaneous_updates(self):
        loop = parse_loop(example("shear"))
        rows = [affine.displacement_rows(update) for update in loop.syntax.updates]
        self.assertEqual(rows[0], ((13, 1, 3, 10),))
        self.assertEqual(set(rows[1]), {(-6, -2, 0, 0), (0, 0, -2, 0)})
        self.assertEqual(rows[2], ((3, 1, 2, 0),))

    def test_triple_for_unseen_coordinate_changes(self):
        data = example("shear")
        for k in (-5, 2, 6):
            spec = generate_verified(data, Shear("s", "x", k, "u")).spec
            atoms = normals(parse_loop(spec), "directions", {(0, 0, 0, 0)})
            self.assertIn(Predicate((1, -3-k, 0, -1), 0, True), atoms)
            self.assertTrue(all(p.equality for p in atoms))

    def test_constant_parts_alone_do_not_certify_directions(self):
        spec = dict(variables=["i", "v"], pre="i == 0 and v == 1", guard="i < 8",
                    branches=[dict(updates={"i": "i+1", "v": "-v+3"})], post="v >= 0")
        self.assertEqual(normals(parse_loop(spec), "directions", {(0, 1)}), set())
        spec["branches"][0]["updates"]["v"] = "v+3"
        self.assertEqual(normals(parse_loop(spec), "directions", {(0, 1)}),
                         {Predicate((3, -1), -1, True)})
        spec["pre"] = "i == 0"
        self.assertFalse(normals(parse_loop(spec), "directions", {(0, 1)}))

    def test_local_directions_have_two_orientations_and_sample_bounds(self):
        loop = parse_loop(example("hidden_branch"))
        atoms = normals(loop, "branches", {(0, 0, 0, 0), (1, 1, 100, 10)})
        self.assertIn(Predicate((0, 2, -1, 0), 0), atoms)
        self.assertIn(Predicate((0, -2, 1, 0), 98), atoms)
        self.assertIn(Predicate((0, -100, 1, 0), 0), atoms)
        self.assertFalse(any(p.equality for p in atoms))

    def test_trial_refines_conjunction_and_falls_back_without_losing_history(self):
        # Start with a spurious equality v = 2*i and a true lower bound.
        guide = affine.AffineGuide("branches")
        guide.pool = [Predicate((2, -1), 0, True), Predicate((2, -1), 0)]
        guide.fresh = set(guide.pool)
        guide.stats["start"] = affine.WINDOW
        history = [Counterexample("initialization", (0, 0)),
                   Counterexample("exit", (2, 1))] * (affine.WINDOW // 2)
        search = SimpleNamespace(history=history)
        budget = Budget(1000)
        self.assertEqual(len(guide.probe(search, budget)), 2)
        history.append(Counterexample("preservation", (0, 0), (1, 3)))
        self.assertEqual(guide.probe(search, budget), (guide.pool[1],))
        history.append(Counterexample("exit", (1, 3)))
        self.assertIsNone(guide.probe(search, budget))
        self.assertEqual(guide.stats["stop"], "no-separator")
        self.assertEqual(len(history), affine.WINDOW + 2)

    def test_skip_early_and_budget_limits(self):
        direct = trial(dict(example("shear"), post="True"))
        self.assertIsNone(direct.linear)
        limited = trial(example("hidden_branch"), max_rounds=2)
        self.assertEqual((limited.status, limited.rounds), ("UNKNOWN", 2))
        with self.assertRaises(SearchStopped):
            list(affine.sparse_normals([(3, 1)], 2, 2, Budget(0)))
        with self.assertRaises(ValueError):
            synthesize(parse_loop(example("shear")), affine="directions")
        with self.assertRaises(ValueError):
            trial(example("shear"), "unknown")
        off = trial(example("shear"), "off", max_rounds=4)
        self.assertNotIn("affine", off.linear)

    def test_actual_bad_transition_is_never_pruned(self):
        data = example("hidden_branch")
        data["branches"][1]["when"] = "x == 1"
        data["post"] = "y >= 0"
        self.assertLess(witness(parse_loop(data), 2, error=True)[-1]["y"], 0)
        self.assertEqual(trial(data, max_rounds=24).status, "UNKNOWN")

    def test_individual_milestones_solve_different_cases(self):
        for name, mode in (("shear", "directions"), ("hidden_branch", "branches")):
            data = example(name)
            result = trial(data, mode)
            self.assertEqual(result.status, "PROVED")
            loop = parse_loop(data)
            proof = " and ".join(p.display(loop.names) for p in result.invariant)
            verify_proof(loop, proof)
            info = result.linear["affine"]
            self.assertTrue(info["sizes"])
            self.assertFalse(info["stop"])
            self.assertTrue(all(a > b for a, b in zip(info["sizes"], info["sizes"][1:])))
            report = explain(loop, proof, info["evidence"])
            verify_proof(loop, report["compact"])
            self.assertIn(2, [e["branch"] for e in report["blocked"]])

    def test_offline_audit_rejects_false_motion_and_impossible_edges(self):
        spec = example("hidden_branch")
        loop = parse_loop(spec)
        row = m6.evaluate((m41.Input("demo", "sample", "", "valid", spec), "M6"))
        counts = Counter()
        m6_report.validate(loop, row, counts)
        self.assertEqual(counts["affine_proofs"], 1)
        stats = json.loads(row["affine"])
        stats["atoms"][0]["coefficients"] = [1, 1, 0, 0]
        with self.assertRaises(ValueError):
            m6_report.validate(loop, dict(row, affine=json.dumps(stats)), Counter())
        with self.assertRaises(ValueError):
            m6_report.check_evidence(loop, [["preservation", [0]*4, [0]*4]])

    def test_cli_proof_and_explanation(self):
        with tempfile.TemporaryDirectory() as directory:
            raw = subprocess.check_output([sys.executable, "-m", "loopinv",
                                           str(EXAMPLES / "affine_hidden_branch.json"),
                                           "--mode", "adaptive-linear", "--affine", "both",
                                           "--modular", "gcd-phase", "--property-candidates", "both-fresh",
                                           "--stage-policy", "adaptive", "--proof-dir", directory])
            report = json.loads(raw)
            self.assertEqual(report["status"], "PROVED")
            self.assertIn(2, [b["branch"] for b in report["affine_explanation"]["blocked"]])
            self.assertEqual(len(report["proof_files"]), 3)
            for path in report["proof_files"].values():
                solver = z3.Solver()
                solver.from_file(path)
                self.assertEqual(solver.check(), z3.unsat)
