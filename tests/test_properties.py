import json
import subprocess
import sys
import tempfile
import unittest
from collections import Counter
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

import z3

from loopinv import m41, m42bc, m44, m44_report, scale
from loopinv.challenge import reset_loop, verify_proof
from loopinv.ice import Budget, Counterexample, SearchStopped
from loopinv.model import parse_loop
from loopinv.properties import MODES, PropertyCandidate, PropertyGuide
from loopinv.synthesis import synthesize


def simple(pre="x == 0", post="x >= 0", guard="x < 3", update="x + 1"):
    return dict(variables=["x"], pre=pre, post=post, guard=guard,
                branches=[dict(updates={"x": update})])


def run_ice(spec, mode="both", **kwargs):
    return synthesize(parse_loop(spec), mode="adaptive-linear", stage_policy="adaptive",
                      property_candidates=mode, **kwargs)


class PropertyTests(unittest.TestCase):
    def test_post_proof_before_pool_generation(self):
        with patch("loopinv.synthesis.fixed_predicates", side_effect=AssertionError):
            result = run_ice(simple(), max_rounds=1)
        self.assertEqual((result.status, result.rounds, result.properties["hit"]), ("PROVED", 1, "Q"))
        self.assertEqual(result.queries, {"generation": 0, "selection": 0, "verification": 3})
        self.assertEqual(set(result.checks), {"initialization", "preservation", "exit"})
        self.assertIsNone(result.linear)

    def test_four_disjunctions_and_shared_round_limit(self):
        spec, _ = reset_loop(4)
        one = run_ice(spec, max_rounds=1)
        self.assertEqual(one.status, "UNKNOWN")
        self.assertFalse(one.checks)
        self.assertEqual(len(one.properties["attempts"]), 1)
        self.assertEqual(one.properties["replayed"], 0)
        for mode in ("both", "both-fresh", "selective"):
            result = run_ice(spec, mode, max_rounds=2)
            self.assertEqual(result.status, "PROVED")
            self.assertEqual(result.rounds, 2)
            self.assertEqual(result.properties["hit"], "P_or_Q")
            self.assertEqual(result.queries["verification"], 4)
            loop = parse_loop(spec)
            verify_proof(loop, result.invariant[0].display(loop.names))

    def test_post_is_not_exit_condition_and_boolean_structure_round_trips(self):
        spec = dict(simple("x == -1 or x == 1", "not (1 < x < 5) and x != 0"), exit="x == 3")
        loop = parse_loop(spec)
        for kind in ("Q", "P_or_Q"):
            atom = PropertyCandidate(loop, kind)
            other = parse_loop(dict(spec, post=atom.display(loop.names)))
            for point in range(-3, 7):
                expected = (point != 0 and not 1 < point < 5)
                self.assertEqual(atom.holds((point,)), expected)
            test = z3.Solver()
            test.add(atom.encode(loop.state) != other.postcondition)
            self.assertEqual(test.check(), z3.unsat)

    def test_invalid_exit_rejected_under_all_modes(self):
        spec = dict(simple(post="x > 0"), exit="True")
        for mode in MODES:
            r = run_ice(spec, mode)
            self.assertEqual(r.status, "UNKNOWN")
            self.assertFalse(r.checks)
            if mode in ("both", "selective"):
                self.assertEqual(r.properties["attempts"][1]["example"]["phase"], "exit")
                self.assertEqual(r.properties["replayed"], 2)

    def test_seeded_positive_and_edge_reach_the_ordinary_learner(self):
        spec = m42bc.noise_spec(3, 2)
        for mode, seeded in (("post", 1), ("both", 2), ("both-fresh", 0), ("selective", 2)):
            r = run_ice(spec, mode)
            self.assertEqual(r.status, "PROVED")
            self.assertEqual(r.properties["hit"], "")
            self.assertEqual(r.properties["replayed"], seeded)
            self.assertEqual(sum(r.adaptive[k] for k in ("positive", "negative", "implications")),
                             r.rounds - len(r.properties["attempts"]) - 1 + seeded)
            verify_proof(parse_loop(spec), " and ".join(c.display(tuple(spec["variables"])) for c in r.invariant))

    def test_one_edge_can_eliminate_both_guesses(self):
        # x=1 -> 2 violates Q and P or Q, but the source is not an entry point.
        spec = simple(post="x <= 1", guard="x == 1")
        r = run_ice(spec, "selective")
        self.assertEqual(r.properties["screened"], "P_or_Q")
        self.assertEqual(r.properties["replayed"], 0)
        self.assertEqual(len(r.properties["attempts"]), 1)
        self.assertEqual(r.status, "PROVED")

    def test_return_to_entry_does_not_screen_the_disjunction(self):
        # A preservation failure for Q whose successor is in P still satisfies P or Q.
        # This artificial edge exercises screening in isolation from the initialization check.
        guide = PropertyGuide(parse_loop(simple(post="x != 0")), "selective")
        guide.try_candidate("Q", Budget(1000), lambda *_: {},
                            lambda *_: Counterexample("preservation", (1,), (0,)))
        self.assertFalse(guide.screened)

    def test_duplicate_examples_inserted_only_once(self):
        guide = PropertyGuide(parse_loop(simple()), "both")
        for kind in MODES["both"]:
            guide.try_candidate(kind, Budget(1000), lambda *_: {},
                                lambda *_: Counterexample("preservation", (1,), (-3,)))
        self.assertEqual(len(guide.examples), 1)

    def test_timeout_is_not_a_proof(self):
        with patch.object(Budget, "check", side_effect=SearchStopped("time budget exhausted")):
            r = run_ice(simple())
        self.assertEqual(r.status, "UNKNOWN")
        self.assertEqual(r.properties["attempts"][0]["outcome"], "interrupted")
        self.assertFalse(r.checks)

    def test_default_and_invalid_modes(self):
        loop = parse_loop(simple())
        self.assertIsNone(synthesize(loop).properties)
        with self.assertRaises(ValueError):
            synthesize(loop, property_candidates="bad")
        with self.assertRaises(ValueError):
            synthesize(loop, property_candidates="post", search="enumerate")
        with self.assertRaises(ValueError):
            synthesize(replace(loop, syntax=None), property_candidates="both")

    def test_witness_audit_rejects_state_and_accounting_tampering(self):
        spec = reset_loop(4)[0]
        item = m41.Input("challenge", "disj_4", "", "valid", spec)
        row = m44.evaluate((item, "M4.4"))
        loop = parse_loop(spec)
        m44_report.validate(loop, row, Counter())
        stats = json.loads(row["properties"])
        for change in (dict(hit="Q"), dict(replayed=1), dict(queries=1)):
            with self.assertRaises(ValueError):
                m44_report.validate(loop, dict(row, properties=json.dumps(dict(stats, **change))), Counter())
        stats["attempts"][0]["example"]["state"] = [0] * len(loop.names)
        with self.assertRaises(ValueError):
            m44_report.validate(loop, dict(row, properties=json.dumps(stats)), Counter())

    def test_replay_is_the_same_selection_workload(self):
        item = next(m42bc.scale_inputs())
        for name in m44.PROFILES | m44.FOLLOWUP:
            row = m44.evaluate((item, name))
            self.assertEqual(row["status"], "CONSISTENT")
            self.assertEqual(row["properties"], "{}")
            self.assertEqual(row["verification_queries"], 0)
            m44_report.validate(parse_loop(item.spec), row, Counter())

    def test_cli_exports_three_recheckable_smt_queries(self):
        with tempfile.TemporaryDirectory() as folder:
            directory = Path(folder)
            spec = directory / "sample.json"
            spec.write_text(json.dumps(scale.scale_spec(8, 3)), encoding="utf-8")
            out = subprocess.check_output([sys.executable, "-m", "loopinv", str(spec),
                                           "--mode", "adaptive-linear", "--property-candidates", "both",
                                           "--proof-dir", str(directory)])
            data = json.loads(out)
            self.assertEqual(data["properties"]["hit"], "P_or_Q")
            self.assertEqual(len(data["proof_files"]), 3)
            for path in data["proof_files"].values():
                solver = z3.Solver()
                solver.from_file(path)
                self.assertEqual(solver.check(), z3.unsat)
