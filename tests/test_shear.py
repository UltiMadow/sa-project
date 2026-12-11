import csv
import json
import tempfile
import unittest
from copy import deepcopy
from pathlib import Path

from loopinv.benchmark import run_benchmark
from loopinv.model import parse_loop, read_spec
from loopinv.shear import FORMULAS, Shear, generate_verified, verify_equivalence
from loopinv.synthesis import MODES, Predicate, synthesize


ROOT = Path(__file__).resolve().parents[1]
EXAMPLES = ROOT / "examples"


class ShearTests(unittest.TestCase):
    def test_four_coefficients_preserve_the_integer_counter(self):
        spec = read_spec(EXAMPLES / "scaled_counter.json")
        for k in (-3, -1, 1, 3):
            with self.subTest(coefficient=k):
                checked = generate_verified(spec, Shear("x", "y", k, "z"))
                self.assertEqual(checked.spec["variables"], ["z", "y", "n"])
                self.assertEqual(checked.variant.deltas, ((1 + 3 * k, 3, 0),))
                self.assertEqual(checked.checks, dict.fromkeys(FORMULAS, "unsat"))

    def test_rewrites_simultaneous_branch_updates(self):
        spec = {
            "variables": ["y", "n", "x"],
            "pre": "n >= 0 and x == 0 and y == 0",
            "guard": "x < n and (y != 2 or x >= 0)",
            "post": "not (x < n)",
            "branches": [
                {"when": "x <= y", "updates": {"x": "y + 1", "y": "x - 1"}},
                {"when": "x > y", "updates": {"y": "y + 2"}},
            ],
        }
        checked = generate_verified(spec, Shear("x", "y", -2, "z"))
        self.assertEqual(checked.spec["variables"], ["y", "n", "z"])
        self.assertEqual(checked.spec["branches"][1]["updates"]["z"], "z - 4")
        self.assertEqual(checked.checks, dict.fromkeys(FORMULAS, "unsat"))

    def test_equivalence_checker_detects_invalid_rewrites(self):
        original = read_spec(EXAMPLES / "scaled_counter.json")
        shear = Shear("x", "y", 1, "z")
        checked = generate_verified(original, shear)
        for field, input_field in (("precondition", "pre"), ("guard", "guard"),
                                   ("transition", "branches"), ("postcondition", "post")):
            with self.subTest(formula=field):
                modified = deepcopy(checked.spec)
                if field == "transition":
                    modified["branches"][0]["updates"]["z"] = "z + 5"
                else:
                    modified[input_field] = "False"
                actual = verify_equivalence(checked.original, parse_loop(modified), shear)
                expected = dict.fromkeys(FORMULAS, "unsat")
                expected[field] = "sat"
                self.assertEqual(actual, expected)

    def test_rejects_ambiguous_or_identity_shears(self):
        spec = read_spec(EXAMPLES / "scaled_counter.json")
        for shear in (Shear("x", "x", 1, "z"), Shear("x", "y", 0, "z"), Shear("x", "y", 1, "n")):
            with self.subTest(shear=shear):
                with self.assertRaises(ValueError):
                    generate_verified(spec, shear)

    def test_branch_refinement_recovers_all_four_branching_variants(self):
        spec = read_spec(EXAMPLES / "branching_counter.json")
        for k in (-3, -1, 1, 3):
            with self.subTest(coefficient=k):
                loop = generate_verified(spec, Shear("i", "total", k, "z")).variant
                self.assertEqual(synthesize(loop, mode="guard").status, "UNKNOWN")
                result = synthesize(loop, mode="guard-branch")
                self.assertEqual(result.status, "PROVED")
                self.assertIn(Predicate((1, -k, -1), 0), result.invariant)
                self.assertGreater(result.candidate_counts["guard-branch"], 0)

    def test_batch_compares_same_constant_pool_and_exports_results(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            manifest = root / "manifest.json"
            manifest.write_text(json.dumps({
                "coefficients": [1],
                "cases": [{"name": "scaled", "input": str(EXAMPLES / "scaled_counter.json"),
                           "target": "x", "source": "y", "new_name": "z", "expected": "valid"}],
            }), encoding="utf-8")
            output = root / "results"
            run_benchmark(manifest, output, max_rounds=128, timeout_ms=10000)
            with (output / "results.csv").open(encoding="utf-8", newline="") as file:
                rows = {row["mode"]: row for row in csv.DictReader(file)}
            self.assertEqual(set(rows), set(MODES))
            self.assertEqual(rows["fixed"]["original_candidates"], rows["fixed"]["variant_candidates"])
            self.assertIn("4", rows["fixed"]["shared_constants"].split())
            self.assertEqual(rows["updates"]["original_status"], "PROVED")
            self.assertEqual(rows["updates"]["variant_status"], "UNKNOWN")
            self.assertEqual(rows["guard"]["variant_status"], "PROVED")
            self.assertEqual(rows["guard-branch"]["variant_status"], "PROVED")
            checks = json.loads((output / "equivalence.json").read_text(encoding="utf-8"))
            self.assertEqual(checks[0]["queries"], dict.fromkeys(FORMULAS, "unsat"))
            self.assertTrue((output / checks[0]["variant"]).is_file())
            self.assertIn("仅原版证明", (output / "summary.md").read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
