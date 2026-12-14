import json
import tempfile
import unittest
from collections import Counter
from pathlib import Path

from loopinv.b1_audit import audit_table, load_rows
from loopinv.benchmark import read_manifest
from loopinv.lam4inv import B2, FLOAT_IDS, REVISION, Index
from loopinv.m33_report import summarize
from loopinv.model import parse_loop
from loopinv.spacer_benchmark import METHODS, run_benchmark
from loopinv.suites import COEFFICIENTS, case_for, dump


class B2Tests(unittest.TestCase):
    def test_frozen_selection_accounts_for_every_input(self):
        selection = json.loads((B2 / "selection.json").read_text(encoding="utf-8"))
        self.assertEqual(selection["revision"], REVISION)
        rows = selection["scan"]
        self.assertEqual([r["id"] for r in rows], list(range(134, 317)))
        self.assertEqual({r["id"] for r in rows if r["split"] == "floating-point"}, FLOAT_IDS)
        self.assertEqual(Counter(r["split"] for r in rows),
                         {"floating-point": 3, "trivial": 11, "unsupported": 50,
                          "duplicate": 12, "b2-dev": 107})
        coefficients, cases = read_manifest(B2 / "b2-dev.json")
        self.assertEqual(coefficients, COEFFICIENTS)
        accepted = [r for r in rows if r["split"] == "b2-dev"]
        self.assertEqual([c["name"] for c in cases], [f"lam4inv_{r['id']}" for r in accepted])
        self.assertEqual(sum("original_only" not in c for c in cases), 102)
        for case, row in zip(cases, accepted):
            self.assertEqual(row["checks"], dict.fromkeys(
                ("entry", "nonstuttering_step", "bad_exit"), "unsat"))
            self.assertEqual(case["expected"], "unclassified")
            self.assertEqual(row["shear"], "original_only" not in case)
        self.assertEqual([r["duplicate_of"] for r in rows if r["id"] in (160, 161)],
                         ["code2inv_124"] * 2)

    def test_equivalence_requires_more_than_matching_ranges(self):
        index = Index()
        spec = dict(variables=["x", "y"], pre="x == y == 0", guard="True", exit="True",
                    branches=[{"updates": {"x": "x+1", "y": "y+2"}}], post="x == y")
        self.assertIsNone(index.add("first", parse_loop(spec)))
        other = dict(variables=["b", "a"], pre="b == 0 and a == 0", guard="True", exit="True",
                     branches=[{"updates": {}}, {"updates": {"a": "a+1", "b": "2+b"}}],
                     post="b == a")
        hit = index.add("copy", parse_loop(other))
        self.assertEqual(hit["duplicate_of"], "first")
        self.assertEqual(hit["renaming"], {"b": "y", "a": "x"})
        self.assertIsNone(index.add("distinct", parse_loop(dict(spec, post="x + y == 0"))))

    def test_parallel_comparison_and_independent_audit(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            manifest = root / "b2-dev.json"
            spec = dict(variables=["x"], pre="x == 0", guard="x < 2",
                        branches=[{"updates": {"x": "x + 1"}}], post="x == 2")
            cases = [case_for("one", spec),
                     case_for("two", dict(spec, variables=["x", "z"], pre="x == z == 0"))]
            dump(manifest, dict(coefficients=[1], cases=cases))
            with self.assertRaisesRegex(ValueError, "workers"):
                run_benchmark(manifest, root, 128, 10000, workers=0)
            run_benchmark(manifest, root, 128, 10000, independent_constants=True, workers=2)
            csv_path = root / "results.csv"
            self.assertEqual(list(load_rows(csv_path)),
                             [(name, k, method) for name, k in (("one", ""), ("two", ""), ("two", "1"))
                              for method in METHODS])
            report = audit_table(csv_path, manifest)
            self.assertEqual(report["runs"], 3 * len(METHODS))
            self.assertEqual(report["equivalence_queries"], 4)
            self.assertGreater(report["ice_proofs"], 0)
            self.assertEqual(report["proof_queries"], 3 * report["ice_proofs"])
            comparison = summarize(root, "B2")
            self.assertIn("| LaM4Inv（开发子集） | adaptive-linear |", comparison)
            self.assertIn("| 全部 | 3 | 0 | 0 | 0 |", comparison)
            lines = csv_path.read_text(encoding="utf-8").splitlines()
            csv_path.write_text("\n".join(lines[:-1]), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "missing"):
                audit_table(csv_path, manifest)


if __name__ == "__main__":
    unittest.main()
