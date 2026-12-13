import csv
import json
import tempfile
import unittest
from collections import Counter
from pathlib import Path

import z3

from loopinv.b1 import selected_splits
from loopinv.benchmark import read_manifest
from loopinv.c_loop import UnsupportedLoop, translate_body
from loopinv.challenge import prepare_challenge, reset_loop, verify_proof, witness
from loopinv.model import parse_loop, read_spec
from loopinv.scale import examples, replay, scale_spec
from loopinv.shear import Shear, generate_verified, verify_equivalence
from loopinv.spacer import check_safety
from loopinv.spacer_benchmark import METHODS, run_benchmark
from loopinv.suites import CORE, DEV, EXTENDED, FINAL, HELD_FAMILIES, HOLDOUT, ROOT, case_for, dump
from loopinv.synthesis import synthesize


class ChoiceTests(unittest.TestCase):
    def test_nested_fresh_choices_and_fallthrough(self):
        text = """int main() { int x, y; while (unknown()) {
            if (x < 2) { if (unknown()) x++; if (unknown()) y += x; }
        }}"""
        guard, branches, early = translate_body(text, ("x", "y"))
        self.assertTrue(early)
        self.assertEqual(guard, "True")
        self.assertEqual(len(branches), 5)
        self.assertEqual(branches[0]["updates"]["y"], "x + y + 1")
        self.assertEqual(branches[3]["updates"], {})
        self.assertIn("not", branches[4]["when"])
        with self.assertRaises(UnsupportedLoop):
            translate_body(text, ("x", "y"), nondeterminism=False)
        for other in ("unknown(x)", "other()", "unknown() && x < 1"):
            with self.assertRaises(UnsupportedLoop):
                translate_body(text.replace("unknown()", other), ("x", "y"))

    def test_zero_or_more_steps_can_exit(self):
        spec = {"variables": ["x"], "pre": "x == 0", "guard": "True", "exit": "True",
                "branches": [{"updates": {"x": "x + 1"}}]}
        for post, steps in (("x > 0", 0), ("x < 1", 1)):
            loop = parse_loop(dict(spec, post=post))
            self.assertEqual(len(witness(loop, steps, error=True)), steps + 1)
            self.assertEqual(check_safety(loop).status, "VIOLATED")
            self.assertEqual(synthesize(loop, mode="adaptive").status, "UNKNOWN")
            with self.assertRaisesRegex(ValueError, "exit"):
                verify_proof(loop, "True")
        safe = parse_loop(dict(spec, post="x >= 0"))
        self.assertEqual(check_safety(safe).status, "PROVED")
        self.assertEqual(synthesize(safe, mode="adaptive").status, "PROVED")

    def test_rewrite_exit_condition_and_detect_dropped_field(self):
        spec, _ = reset_loop(1)
        spec.update(exit="x >= 1")
        shear = Shear("x", "y0", 3, "s")
        pair = generate_verified(spec, shear)
        self.assertIn("s", pair.spec["exit"])
        self.assertEqual(pair.checks["exit_condition"], "unsat")
        dropped = dict(pair.spec)
        del dropped["exit"]
        checks = verify_equivalence(pair.original, parse_loop(dropped), shear)
        self.assertEqual(checks["exit_condition"], "sat")


class BenchmarkTests(unittest.TestCase):
    def test_frozen_membership_no_evaluation_of_reserved_cases(self):
        self.assertEqual(selected_splits("dev"), DEV)
        self.assertEqual(selected_splits("final"), FINAL)
        self.assertFalse(set(DEV) & set(FINAL))
        with self.assertRaises(ValueError):
            selected_splits("holdout")
        ids = set()
        for split in ("core", "extended-dev", *FINAL):
            ks, cases = read_manifest(ROOT / f"{split}.json")
            self.assertEqual(ks, [-3, -1, 1, 3])
            numbers = [int(c["name"].split("_")[-1]) for c in cases]
            self.assertFalse(ids.intersection(numbers))
            ids.update(numbers)
            if split in FINAL:
                self.assertTrue(all(c["expected"] == "unclassified" for c in cases))
            if split in ("core", "holdout"):
                self.assertEqual(numbers, list(CORE if split == "core" else HOLDOUT))
            else:
                groups = [group for name, group in EXTENDED.items()
                          if (name in HELD_FAMILIES) == (split in FINAL)]
                self.assertEqual(set(numbers), set().union(*groups))
        self.assertEqual(len(ids), 83)
        ledger = read_spec(ROOT / "selection.json")["scan"]
        self.assertEqual(len(ledger), 133)
        self.assertEqual(Counter(row["split"] for row in ledger),
                         {"core": 12, "holdout": 33, "extended-dev": 29, "extended-test": 9,
                          "duplicate": 49, "trivial": 1})
        self.assertTrue(all(list(row["checks"].values()) == ["unsat"] * 3 for row in ledger))

    def test_original_only_inputs_still_run_all_methods(self):
        case = case_for("single", {"variables": ["x"], "pre": "x == 0", "guard": "x < 2",
                                  "branches": [{"updates": {"x": "x + 1"}}], "post": "x == 2"})
        self.assertIn("original_only", case)
        with tempfile.TemporaryDirectory() as temp:
            output = Path(temp) / "output"
            manifest = Path(temp) / "single.json"
            dump(manifest, {"coefficients": [1], "cases": [case]})
            run_benchmark(manifest, output, 128, 10000, independent_constants=True)
            with (output / "results.csv").open(encoding="utf-8") as file:
                rows = list(csv.DictReader(file))
            self.assertEqual([r["method"] for r in rows], list(METHODS))
            self.assertTrue(all(not r["coefficient"] and r["status"] == "PROVED" for r in rows))
            self.assertEqual(json.loads((output / "equivalence.json").read_text()), [])

    def test_challenge_regeneration_and_certificates(self):
        with tempfile.TemporaryDirectory() as temp:
            prepare_challenge(Path(temp))
            data = read_spec(Path(temp) / "challenge.json")
            self.assertEqual(data, read_spec(ROOT / "challenge.json"))
            certs = read_spec(Path(temp) / "certificates.json")
        self.assertEqual(Counter(c["expected"] for c in data["cases"]), {"valid": 20, "invalid": 4})
        self.assertEqual(len(certs), 24)
        for case in data["cases"]:
            self.assertNotIn("invariant", case)
            cert = certs[case["name"]]
            self.assertIn("trace", cert)
            self.assertEqual("invariant" in cert, case["expected"] == "valid")

    def test_scale_grid_and_replays(self):
        for k in range(5):
            loop = parse_loop(scale_spec(4, k))
            self.assertEqual(len(examples(k)), 3 + max(1, k))
            for method in ("disjunctive", "adaptive"):
                data = replay(loop, 4, k, method)
                self.assertEqual(data["status"], "CONSISTENT")
                if method == "adaptive":
                    self.assertEqual(data["selectors"], 8*k)
                    self.assertEqual(data["expansions"], k)
                else:
                    self.assertEqual(data["candidates"], 24)
            self.assertEqual(loop.constants, parse_loop(scale_spec(8, k)).constants)

    def test_disjunction_cap_explains_four_bound_failure(self):
        spec, inv = reset_loop(4)
        loop = parse_loop(spec)
        verify_proof(loop, inv)
        self.assertEqual(synthesize(loop, mode="adaptive").reason, "adaptive disjunction limit reached")
        result = synthesize(loop, mode="adaptive", max_disjunctions=4)
        self.assertEqual(result.status, "PROVED")
        self.assertEqual(result.adaptive["expansions"], 4)
