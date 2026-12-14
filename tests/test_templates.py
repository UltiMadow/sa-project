import csv
import json
import subprocess
import sys
import tempfile
import unittest
from collections import Counter
from pathlib import Path
from unittest.mock import patch

import z3

from loopinv import m41, m42bc, m42bc_report
from loopinv.challenge import verify_proof
from loopinv.ice import Budget, Counterexample, Predicate, SearchStopped
from loopinv.linear import LinearAtom, LinearIceSearch, branch_arms
from loopinv.m42bc_repeat import disagreements
from loopinv.model import parse_loop
from loopinv.suites import FINAL, dump
from loopinv.synthesis import synthesize
from loopinv.templates import Evidence, TemplateGuide, branch_origins, crossing_points


def edge(p, q):
    return Counterexample("preservation", p, q)


def two_phases(bound=200):
    return dict(variables=["x", "y"], pre="x == 0 and y == 0", guard=f"x < {2*bound}",
                branches=[dict(when=f"x < {bound}", updates=dict(x="x+1", y="y+1")),
                          dict(when=f"x >= {bound}", updates=dict(x="x+1", y="y-1"))],
                post="y == 0")


def get_search(mode):
    loop = parse_loop(m42bc.noise_spec(4, 2))
    s = LinearIceSearch([Predicate((0, 0, 0, 0), -1)], (), (), 0, loop, 1, 32,
                        TemplateGuide(mode, False))
    s.atoms = [LinearAtom(0, 4, ())]
    s.constrain()
    return s


class EvidenceTests(unittest.TestCase):
    def test_propagation_respects_one_way_implications_and_cycles(self):
        data = Evidence.collect([edge((1,), (2,)), edge((0,), (1,)), edge((2,), (1,)),
                                 edge((4,), (5,)), edge((5,), (6,)), edge((8,), (9,)),
                                 edge((8,), (0,)), edge((6,), (9,)),
                                 Counterexample("initialization", (0,)), Counterexample("exit", (6,))])
        self.assertEqual(data.positive, {(0,), (1,), (2,)})
        self.assertEqual(data.negative, {(4,), (5,), (6,)})
        self.assertNotIn((8,), data.positive)
        self.assertNotIn((9,), data.negative)

    def test_projection_and_equality_exclusion(self):
        s = get_search("sparse")
        data = Evidence({(0, 0, 0, 0), (1, 0, 0, 2), (1, 0, 0, 3)}, {(1, 0, 0, 1)},
                        [((0, 0, 0, 0), (1, 0, 0, 2))])
        self.assertEqual(data.support(4, 2), (0, 3))
        solver = z3.Solver()
        solver.add(*s.guide.restrictions(s, data, 2))
        atom = s.atoms[0]
        solver.add(atom.arm == 0)
        self.assertEqual(solver.check(atom.equality), z3.unsat)
        self.assertEqual(solver.check(atom.a[1] != 0), z3.unsat)
        self.assertEqual(solver.check(atom.a[3] == -1, atom.a[0] == 2), z3.sat)

    def test_direction_bias_allows_decrease_but_not_increase(self):
        s = get_search("directions")
        data = Evidence.collect([edge((0, 0, 0, 0), (1, 0, 0, 2)), edge((0, 0, 0, 0), (1, 0, 0, 3))])
        atom = s.atoms[0]
        solver = z3.Solver()
        solver.add(*s.guide.restrictions(s, data, 2))
        solver.add(atom.a[3] == -1, atom.a[0] == 2)
        self.assertEqual(solver.check(), z3.sat)
        self.assertEqual(solver.check(atom.equality), z3.unsat)
        solver = z3.Solver()
        solver.add(*s.guide.restrictions(s, data, 2))
        solver.add(atom.a[3] == -1, atom.a[0] == 3)
        self.assertEqual(solver.check(), z3.unsat)

    def test_guard_crossing_is_a_suggestion_not_a_positive(self):
        arms = branch_arms(parse_loop(two_phases()))
        data = Evidence.collect([Counterexample("initialization", (0, 0)), edge((0, 0), (1, 1)),
                                 edge((199, 99), (200, 100)), edge((200, 80), (201, 79))])
        self.assertEqual(data.local(arms[0]).deltas(), [(1, 1)])
        self.assertEqual(data.local(arms[1]).deltas(), [(1, -1)])
        self.assertIn((200, 200), crossing_points(data, arms))
        self.assertEqual(branch_origins(data, arms), [(0, 0), (200, 200)])
        self.assertNotIn((200, 200), data.positive)

    def test_guarded_offset_does_not_relax_slopes_or_free_intercepts(self):
        for slope, intercept, equality, expected in [
            (1, 400, True, z3.sat), (1, 399, True, z3.unsat),
            (1, 400, False, z3.unsat), (33, 6800, True, z3.unsat),
        ]:
            atom = LinearAtom(0, 2, (Predicate((1, 0), 199),))
            opt = z3.Optimize()
            atom.constrain(opt, 32, (200, 200))
            opt.add(atom.a[0] == slope, atom.a[1] == 1, atom.arm == 1, atom.equality == equality,
                    atom.b == intercept)
            self.assertEqual(opt.check(), expected)


class TemplateTests(unittest.TestCase):
    def test_repeat_keeps_only_differences_within_each_offset_policy(self):
        rows = [dict(split="b2-dev", case="test", coefficient="3", profile=name,
                     status="PROVED" if offsets else "UNKNOWN")
                for name, (_, offsets) in m42bc.PROFILES.items()]
        self.assertFalse(disagreements(rows))
        rows[1]["status"] = "PROVED"
        self.assertEqual(disagreements(rows), {("b2-dev", "test", "3")})

    def test_scope_is_removed_on_local_unsat_and_timeout(self):
        for timeout in (False, True):
            s = get_search("sparse")
            budget = Budget(5000)
            # A single unprojected direction is feasible but both projections exclude it.
            s.optimizer.add(s.atoms[0].a[3] == 1)
            if timeout:
                with patch.object(budget, "check", side_effect=SearchStopped("local timeout")):
                    self.assertIsNone(s.guide.try_fit(s, budget))
                self.assertEqual(s.guide.timeouts, 1)
            else:
                self.assertIsNone(s.guide.try_fit(s, budget))
            self.assertTrue(s.guide.disabled)
            self.assertIsNotNone(s.select_once(budget))
            self.assertEqual(s.fitted[0].coefficients[3], 1)

    def test_global_timeout_cannot_be_swallowed(self):
        s = get_search("both")
        budget = Budget(5000)
        def expire(*args, **kwargs):
            budget.deadline = 0
            raise SearchStopped("local timeout")
        with patch.object(budget, "check", side_effect=expire):
            with self.assertRaisesRegex(SearchStopped, "budget exhausted"):
                s.select_once(budget)
        self.assertEqual(s.optimizer.check(), z3.sat)

    def test_optional_guidance_and_invalid_program(self):
        loop = parse_loop(m42bc.noise_spec(4, 2))
        with self.assertRaisesRegex(ValueError, "adaptive-linear"):
            synthesize(loop, linear_templates="sparse")
        with self.assertRaisesRegex(ValueError, "adaptive-linear"):
            synthesize(loop, derived_offsets=True)
        with self.assertRaisesRegex(ValueError, "valid strategy"):
            synthesize(loop, mode="adaptive-linear", linear_templates="typo")
        plain = synthesize(loop, mode="adaptive-linear")
        self.assertNotIn("template_trials", plain.linear)
        for mode in ("sparse", "directions", "both"):
            r = synthesize(loop, mode="adaptive-linear", linear_templates=mode, strengthen=True)
            self.assertEqual(r.status, "PROVED")
            self.assertGreater(r.linear["template_trials"], 0)
            verify_proof(loop, " and ".join(p.display(loop.names) for p in r.invariant))
        bad = parse_loop(dict(two_phases(), post="y == 1"))
        result = synthesize(bad, mode="adaptive-linear", linear_templates="both", derived_offsets=True,
                            strengthen=True, max_rounds=20, timeout_ms=1500)
        self.assertEqual(result.status, "UNKNOWN")
        self.assertIsNone(result.invariant)
        self.assertFalse(result.checks)

    def test_cli_branch_equalities_and_three_checks(self):
        spec = two_phases()
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "loop.json"
            dump(path, spec)
            args = [sys.executable, "-m", "loopinv", str(path), "--mode", "adaptive-linear",
                    "--linear-templates", "both", "--strengthen", "--derived-offsets"]
            r = json.loads(subprocess.check_output(args, text=True))
        self.assertEqual(r["status"], "PROVED")
        self.assertGreater(r["linear"]["branch_trials"], 0)
        self.assertEqual(r["linear"]["offset_origins"], 2)
        self.assertIn("400", r["linear"]["learned"])
        verify_proof(parse_loop(spec), " and ".join(r["invariant"]))

    def test_archived_rows_and_fixed_samples_checked_separately(self):
        self.assertFalse(set(m41.MANIFESTS).intersection(FINAL))
        items = list(m42bc.scale_inputs())
        self.assertEqual(Counter(i.split for i in items), {"full": 30, "replay": 30, "variables": 30})
        replay = next(i for i in items if i.split == "replay" and i.coefficient == "2")
        r = m42bc.evaluate((replay, "ABC"))
        loop = parse_loop(replay.spec)
        self.assertEqual(r["status"], "CONSISTENT")
        self.assertEqual(m42bc_report.verify_replay(loop, r), 5)
        with self.assertRaisesRegex(ValueError, "inconsistent replay"):
            m42bc_report.verify_replay(loop, dict(r, invariant="True"))
        simple = m41.Input("b2-dev", "tiny", "", "valid", dict(two_phases(), post="True"))
        rows = [m42bc.evaluate((simple, p)) for p in m42bc.PROFILES]
        with tempfile.TemporaryDirectory() as temp, patch(
                "loopinv.m41_report.development_inputs", return_value=[simple]):
            folder = Path(temp)
            path = folder / "results.csv"
            with path.open("w", newline="", encoding="utf-8") as f:
                writer = csv.DictWriter(f, fieldnames=rows[0])
                writer.writeheader()
                writer.writerows(rows)
            dump(folder / "config.json", dict(**m42bc.settings(False), workers=1,
                                               csv_sha256=m41.digest(path)))
            data, report = m42bc_report.audit(folder, False)
            self.assertEqual(report["proof_queries"], 18)
            self.assertIn("LaM4Inv（开发子集）", m42bc_report.summary(data, 1, False))
            path.write_text("bad", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "mismatch"):
                m42bc_report.audit(folder, False)


if __name__ == "__main__":
    unittest.main()
