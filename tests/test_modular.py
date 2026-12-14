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
from loopinv.congruence import Congruence, InvariantParser
from loopinv.ice import Budget, Counterexample, Predicate, SearchStopped
from loopinv.model import parse_loop
from loopinv.modular import ModularGuide, divisors, normalized, projected_gcd
from loopinv.synthesis import synthesize


def spec(family, m):
    return synthetic_modular.make_case(family, m)[0]


def run(specification, mode="gcd", **kwargs):
    return synthesize(parse_loop(specification), mode="adaptive-linear", stage_policy="adaptive",
                      property_candidates="both-fresh", modular=mode, **kwargs)


class CongruenceTests(unittest.TestCase):
    def test_python_z3_and_serialized_predicate_agree_on_negative_values(self):
        names = ("x", "y")
        u, v = z3.Ints("u v")
        for m in (2, 3, 4, 7, 8, 31):
            atom = Congruence((-1, 5), m, -3)
            parser = InvariantParser(names)
            printed = parser.boolean(parser.parse(atom.display(names), "invariant"), (u, v))
            solver = z3.Solver()
            solver.add(z3.Or(printed != atom.encode((u, v)), printed != ((-u + 5*v) % m == (-3) % m)))
            self.assertEqual(solver.check(), z3.unsat)
            for x in range(-10, 11):
                self.assertEqual(atom.holds((x, -7)), (-x-35) % m == (-3) % m)

    def test_normalization_and_invalid_atoms(self):
        self.assertEqual(Congruence((1, -1), 2, -1), Congruence((1, 1), 2, 1))
        for args in [((1,), 1, 0), ((1,), -2, 0), ((2,), 2, 0), ((1,), 2, True), ((0,), 3, 1)]:
            with self.assertRaises(ValueError):
                Congruence(*args)
        self.assertEqual(list(normalized([(0, 0), (2, -4), (-1, 2), (1, 1)])), [(1, -2), (1, 1)])

    def test_restricted_grammar_and_invalid_certificate(self):
        loop = parse_loop(spec("stride", 3))
        for text in ("x % 0 == 0", "x % x == 0", "x % 2 == 2", "x % -3 == 0",
                     "x % 3 == 2", "x % 3 == 1"):
            with self.assertRaises(ValueError):
                verify_proof(loop, text)
        with self.assertRaises(ValueError):
            parse_loop(dict(spec("stride", 3), post="x % 3 == 1"))
        with self.assertRaises(ValueError):
            parse_loop(dict(spec("stride", 3), branches=[dict(updates={"x": "x % 3"})]))

    def test_composite_and_degenerate_gcd(self):
        self.assertEqual(projected_gcd((1, -1), [(5, 1), (1, 9), (7, 7)]), 4)
        self.assertEqual(projected_gcd((1,), []), 0)
        self.assertEqual(divisors(0), ())
        self.assertEqual(divisors(1), ())
        self.assertEqual(divisors(-12), (12, 6, 4, 3, 2))
        self.assertEqual(divisors(64), (32, 16, 8, 4, 2))
        self.assertEqual(divisors(37), ())

    def test_positive_closure_and_nonreachable_edge_are_distinct(self):
        # A propagated positive gives GCD 4. The isolated -2 -> -1 edge is not a positive.
        loop = parse_loop(dict(spec("stride", 4), pre="x == 0",
                               branches=[dict(when="x>=0", updates={"x": "x+4"}),
                                         dict(when="x<0", updates={"x": "x+1"})]))
        history = [Counterexample("initialization", (0,)),
                   Counterexample("preservation", (0,), (4,)),
                   Counterexample("preservation", (-2,), (-1,))]
        search = SimpleNamespace(loop=loop, pool=[Predicate((1,), 0)], history=history)
        guide = ModularGuide("gcd")
        atoms = guide.discover(search, Budget(1000))
        self.assertEqual(guide.stats["positives"], 2)
        self.assertIn(Congruence((1,), 4, 0), atoms)
        self.assertEqual(ModularGuide("gcd-screened").discover(search, Budget(1000)), [])

    def test_entry_screening_discards_sample_specific_accidents(self):
        loop = parse_loop(dict(spec("stride", 6), pre="x == 0 or x == 2"))
        search = SimpleNamespace(loop=loop, pool=[], history=[Counterexample("initialization", (0,))])
        guide = ModularGuide("gcd-screened")
        self.assertEqual(guide.discover(search, Budget(1000)), [Congruence((1,), 2, 0)])
        self.assertEqual(guide.stats["entry_pruned"], 2)
        self.assertGreaterEqual(guide.stats["queries"], 2)

    def test_gcd_discovers_moduli_and_replays_old_examples(self):
        for family, m in (("stride", 5), ("relation", 8), ("cycle", 3)):
            data = spec(family, m)
            r = run(data)
            self.assertEqual(r.status, "PROVED")
            self.assertGreater(r.adaptive["replayed_examples"], 0)
            self.assertGreater(r.candidate_counts["modular"], 0)
            self.assertTrue(any(isinstance(c, Congruence) and c.modulus == m for c in r.invariant))
            loop = parse_loop(data)
            verify_proof(loop, " and ".join(c.display(loop.names) for c in r.invariant))

    def test_parity_only_and_disabled_mode(self):
        data = spec("stride", 2)
        result = run(data, "parity")
        self.assertEqual(result.status, "PROVED")
        self.assertTrue(all(a["modulus"] == 2 for a in result.linear["modular"]["atoms"]))
        old = run(data, "off", max_linear=0)
        self.assertNotIn("modular", old.linear)
        self.assertEqual(old.status, "UNKNOWN")
        with self.assertRaises(ValueError):
            synthesize(parse_loop(data), modular="gcd")
        with self.assertRaises(ValueError):
            run(data, "bad")

    def test_budget_and_early_probes(self):
        data = spec("cycle", 4)
        limited = run(data, max_rounds=1)
        self.assertEqual(limited.status, "UNKNOWN")
        self.assertEqual(limited.rounds, 1)
        self.assertIsNone(limited.linear)
        direct = run(dict(data, post="True"))
        self.assertEqual(direct.status, "PROVED")
        self.assertIsNone(direct.linear)
        search = SimpleNamespace(loop=parse_loop(data), pool=[], history=[])
        with self.assertRaises(SearchStopped):
            ModularGuide("gcd").discover(search, Budget(0))

    def test_manifest_has_separate_ground_truth(self):
        data = json.loads(m5.MANIFEST.read_text(encoding="utf-8"))
        audit = synthetic_modular.validate(data)
        self.assertEqual(audit["reference_queries"], 72)
        self.assertEqual(audit["reachable_safe_exits"], 24)
        self.assertEqual(len(audit["error_traces"]), 6)
        inputs = list(m5.synthetic_inputs())
        self.assertEqual(len(inputs), 30)
        self.assertEqual(len({i.name for i in inputs}), 30)
        for item in inputs:
            self.assertNotIn("reference", item.spec)
            self.assertNotIn("period", item.spec)
            if item.expected == "invalid":
                self.assertEqual(run(item.spec).status, "UNKNOWN")
        data["cases"][0]["expected"] = "invalid"
        with self.assertRaises(ValueError):
            synthetic_modular.validate(data)

    def test_audit_rejects_wrong_modulus_or_unrecorded_atoms(self):
        item = next(i for i in m5.synthetic_inputs() if i.name == "stride_5")
        loop = parse_loop(item.spec)
        row = m5.evaluate((item, "gcd"))
        m5_report.validate(loop, row, Counter())
        stats = json.loads(row["modular"])
        stats["atoms"][0]["modulus"] = 7
        with self.assertRaises(ValueError):
            m5_report.validate(loop, dict(row, modular=json.dumps(stats)), Counter())
        with self.assertRaises(ValueError):
            m5_report.validate(loop, dict(row, invariant="(x) % 7 == 0"), Counter())

    def test_removing_modular_terms_checks_the_specific_certificate(self):
        data = spec("stride", 5)
        loop = parse_loop(data)
        proof = "x <= 151 and (x) % 5 == 1"
        verify_proof(loop, proof)
        self.assertEqual(m5_report.check_without_modular(loop, proof), "sat")
        trivial = parse_loop(dict(data, post="True"))
        self.assertEqual(m5_report.check_without_modular(trivial, "(x) % 5 == 1"), "unsat")

    def test_cli_exports_replayable_modulo_proof(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "input.json"
            path.write_text(json.dumps(spec("stride", 7)), encoding="utf-8")
            raw = subprocess.check_output([sys.executable, "-m", "loopinv", str(path),
                                           "--mode", "adaptive-linear", "--modular", "gcd",
                                           "--property-candidates", "both-fresh", "--proof-dir", folder])
            answer = json.loads(raw)
            self.assertEqual(answer["status"], "PROVED")
            self.assertTrue(any("% 7" in p for p in answer["invariant"]))
            self.assertEqual(len(answer["proof_files"]), 3)
            for filename in answer["proof_files"].values():
                solver = z3.Solver()
                solver.from_file(filename)
                self.assertEqual(solver.check(), z3.unsat)
