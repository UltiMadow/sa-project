import csv
import json
import tempfile
import unittest
from pathlib import Path

from loopinv.model import load_loop, parse_loop
from loopinv.shear import FORMULAS
from loopinv.spacer import check_safety
from loopinv.spacer_benchmark import METHODS, run_benchmark


EXAMPLES = Path(__file__).resolve().parents[1] / "examples"


class SpacerTests(unittest.TestCase):
    def test_proves_safe_loop_and_finds_reachable_failure(self):
        for name, expected in (("scaled_counter", "PROVED"), ("wrong_assertion", "VIOLATED")):
            with self.subTest(name=name):
                result = check_safety(load_loop(EXAMPLES / f"{name}.json"))
                self.assertEqual(result.status, expected)

    def test_disabled_loop_body_is_not_reachable(self):
        loop = parse_loop({
            "variables": ["x"], "pre": "x == 0", "guard": "x < 0",
            "branches": [{"updates": {"x": "x + 1"}}], "post": "x == 0",
        })
        self.assertEqual(check_safety(loop).status, "PROVED")

    def test_comparison_runs_each_input_once_and_verifies_each_variant(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            manifest = root / "manifest.json"
            manifest.write_text(json.dumps({
                "coefficients": [-1, 1],
                "cases": [{"name": "scaled", "input": str(EXAMPLES / "scaled_counter.json"),
                           "target": "x", "source": "y", "new_name": "z", "expected": "valid"}],
            }), encoding="utf-8")
            output = root / "results"
            run_benchmark(manifest, output, max_rounds=128, timeout_ms=10000)
            with (output / "results.csv").open(encoding="utf-8", newline="") as file:
                rows = list(csv.DictReader(file))
            self.assertEqual(len(rows), 3 * len(METHODS))
            for method in METHODS:
                self.assertEqual({row["coefficient"] for row in rows if row["method"] == method},
                                 {"", "-1", "1"})
            self.assertEqual({row["status"] for row in rows if row["method"] == "spacer"}, {"PROVED"})
            for row in rows:
                if row["method"] == "disjunctive":
                    self.assertGreater(int(row["disjunctions_added"]), 0)
                    self.assertTrue(row["invariant"])
                elif row["method"] == "syntax":
                    self.assertEqual(row["disjunctions_added"], "0")
                elif row["method"] == "adaptive":
                    self.assertEqual(row["disjunctions_added"], "0")
                    self.assertEqual(row["expansions"], "0")
                    self.assertEqual(row["selectors"], "0")
                    self.assertGreaterEqual(float(row["selection_ms"]), 0)
                    self.assertEqual(row["status"], "PROVED")
            checks = json.loads((output / "equivalence.json").read_text(encoding="utf-8"))
            self.assertEqual(len(checks), 2)
            for record in checks:
                self.assertEqual(record["queries"], dict.fromkeys(FORMULAS, "unsat"))
            report = (output / "summary.md").read_text(encoding="utf-8")
            self.assertIn("| `spacer` | 1/1 (100.0%) | 2/2 (100.0%) | 2/2 (100.0%) |", report)


if __name__ == "__main__":
    unittest.main()
