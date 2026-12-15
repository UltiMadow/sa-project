import json
import subprocess
import sys
import tempfile
import unittest
from collections import Counter
from pathlib import Path
from types import SimpleNamespace

import z3

from loopinv import m41, m63, m63_report
from loopinv.challenge import verify_proof, witness
from loopinv.ice import Budget, Counterexample, Disjunction, Predicate, SearchStopped
from loopinv.model import parse_loop, read_spec
from loopinv.phase_equalities import MAX_ROUNDS, PhaseEqualities, hypotheses
from loopinv.shear import Shear, generate_verified
from loopinv.synthesis import synthesize

EXAMPLE = Path(__file__).resolve().parents[1] / "examples" / "phase_alternating.json"
FLAG = (1, 0, 0)
ARMS = (Predicate(FLAG, 1, True, True), Predicate(FLAG, 1, True))
POST = (Predicate((0, -2, 2), 0, True),)
POINTS = {(1, -3, -3), (1, 4, 4), (0, 3, 2), (0, 0, -1)}


class PhaseEqualityTests(unittest.TestCase):
    def test_partition_normalization_and_clause_budget(self):
        clauses, bounds = hypotheses(ARMS, POST, POINTS, 2, Budget(1000))
        self.assertEqual(clauses, [Disjunction(arm, Predicate((0, 1, -1), value, True))
                                   for arm, value in zip(ARMS, (0, 1))])
        self.assertIn(Predicate(FLAG, 1), bounds)
        self.assertIn(Predicate((-1, 0, 0), 0), bounds)
        self.assertTrue(all(c.holds(p) for c in clauses + bounds for p in POINTS))
        for limit in (0, 1):
            self.assertEqual(hypotheses(ARMS, POST, POINTS, limit, Budget(1000))[0], clauses[:limit])

    def test_guard_does_not_displace_complementary_pieces(self):
        progress = Predicate((0, 1, 0), 0)
        points = {(1, 0, 0), (0, 1, 0)}
        clauses, _ = hypotheses(ARMS, (progress, *POST), points, 2, Budget(1000), [(0, -2, 0)])
        self.assertEqual([c.right.coefficients for c in clauses], [(0, 1, -1)] * 2)
        with self.assertRaises(SearchStopped):
            hypotheses(ARMS, POST, POINTS, 2, Budget(0))

    def test_no_vacuous_or_nonconstant_equalities(self):
        for points in (set(), {(1, 0, 0)}, {(1, 0, 0), (0, 1, 1)},
                       POINTS | {(1, 2, 1), (0, 0, 0)}):
            self.assertFalse(hypotheses(ARMS, POST, points, 3, Budget(1000))[0])

    def test_spurious_equality_removed_by_reachable_edge(self):
        budget = Budget(1000)
        trial = PhaseEqualities()
        search = SimpleNamespace(history=[Counterexample("initialization", p) for p in sorted(POINTS)],
                                 pool=[], limit=2, exit_atoms=POST, modular=None,
                                 loop=SimpleNamespace(guard_bounds=(), names=("flag", "i", "j")))
        trial.prepare(search, ARMS, [], budget)
        initial = trial.probe(search, budget)
        self.assertIn(trial.pool[0], initial)
        search.history.append(Counterexample("preservation", (0, 3, 2), (1, 3, 2)))
        reduced = trial.probe(search, budget)
        self.assertNotIn(trial.pool[0], reduced)
        self.assertIn(trial.pool[1], reduced)
        search.history.append(Counterexample("exit", (1, 3, 2)))
        self.assertIsNone(trial.probe(search, budget))
        self.assertFalse(trial.active)
        self.assertEqual(len(search.history), len(POINTS) + 2)
        trial.stats["sizes"] = [2] * MAX_ROUNDS
        self.assertIsNone(trial.probe(search, budget))
        self.assertEqual(trial.stats["stop"], "round-cap")

    def test_flag_validation_disabled_and_early_stops(self):
        loop = parse_loop(read_spec(EXAMPLE))
        with self.assertRaises(ValueError):
            synthesize(loop, phase_equalities=True)
        for options in ({}, {"phase_equalities": True, "max_disjunctions": 0}):
            r = synthesize(loop, mode="adaptive-linear", max_rounds=2, **options)
            self.assertNotIn("phase_equalities", r.linear)
        r = synthesize(loop, mode="adaptive-linear", phase_equalities=True, max_rounds=2)
        self.assertEqual((r.status, r.rounds), ("UNKNOWN", 2))

    def test_unsafe_branch_is_still_checked(self):
        data = read_spec(EXAMPLE)
        # A nondeterministic alternative advances the counter but skips i += 1.
        data["branches"].append({"when": "b == 1", "updates": {"b": "0", "s": "s - 3*b + 1"}})
        loop = parse_loop(data)
        witness(loop, 2, error=True)
        self.assertEqual(len(m63_report.short_error(loop)), 3)
        self.assertIsNone(m63_report.short_error(parse_loop(read_spec(EXAMPLE))))
        result = synthesize(loop, mode="adaptive-linear", phase_equalities=True,
                            modular="gcd-phase", affine="both", max_rounds=30)
        self.assertEqual(result.status, "UNKNOWN")
        self.assertIsNone(result.invariant)

    def test_real_versions_and_audit_rejects_bad_evidence(self):
        cases = json.loads(m41.MANIFESTS["b2-dev"].read_text(encoding="utf-8"))["cases"]
        for name, k in m63.MISSED:
            case = next(c for c in cases if c["name"] == name)
            shear = Shear(case["target"], case["source"], int(k), case["new_name"])
            spec = generate_verified(case["spec"], shear).spec
            # Do not expose benchmark or rewrite identifiers to the learner.
            row = m63.evaluate((m41.Input("demo", "renamed", "", "unclassified", spec), "M6.3"))
            loop = parse_loop(spec)
            self.assertEqual(row["status"], "PROVED")
            self.assertEqual(row["linear_queries"], 0)
            verify_proof(loop, row["invariant"])
            counts = Counter()
            m63_report.validate(loop, row, counts)
            self.assertEqual(counts["regional_proofs"], 1)
            self.assertEqual(counts["without_clauses_sat"], 1)
            self.assertEqual(row["regional"]["without_modular"], "sat")
            verify_proof(loop, row["regional"]["compact"])
            for key in ("prefix", "clauses"):
                info = json.loads(row["phase_equalities"])
                if key == "prefix":
                    info[key][0][0] += 5
                else:
                    info[key][0] = "True"
                with self.assertRaises(ValueError):
                    m63_report.validate(loop, dict(row, phase_equalities=json.dumps(info)), Counter())

    def test_cli_rechecks_exported_obligations(self):
        with tempfile.TemporaryDirectory() as folder:
            raw = subprocess.check_output([sys.executable, "-m", "loopinv", str(EXAMPLE),
                                           "--mode", "adaptive-linear", "--affine", "both",
                                           "--phase-equalities", "--modular", "gcd-phase",
                                           "--property-candidates", "both-fresh", "--stage-policy", "adaptive",
                                           "--proof-dir", folder])
            result = json.loads(raw)
            self.assertEqual(result["status"], "PROVED")
            self.assertTrue(result["linear"]["phase_equalities"]["sizes"])
            verify_proof(parse_loop(read_spec(EXAMPLE)), result["affine_explanation"]["compact"])
            self.assertEqual(set(result["proof_files"]), {"initialization", "preservation", "exit"})
            for path in result["proof_files"].values():
                solver = z3.Solver()
                solver.from_file(path)
                self.assertEqual(solver.check(), z3.unsat)

    def test_controls_and_frozen_inputs(self):
        profiles = m63.experiment("dev")["profiles"]
        self.assertEqual(profiles["M6.3"], dict(profiles["M6"], phase_equalities=True))
        self.assertFalse(profiles["both-fresh"]["phase_equalities"])
        self.assertEqual(set(m63.experiment("serial")["profiles"]), {"M6", "M6.3"})
        self.assertEqual(set(m63.experiment("dev")["manifests"]), set(m41.MANIFESTS))
