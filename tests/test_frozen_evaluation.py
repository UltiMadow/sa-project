import tempfile
import unittest
from collections import Counter
from pathlib import Path
from unittest.mock import patch

from evaluation import catalog, frozen, variant
from evaluation.audit import load, transport, validate
from evaluation.report import metrics
from loopinv import m41, m63, model, suites
from loopinv.challenge import verify_proof
from loopinv.shear import Shear, generate_verified

SPEC = dict(variables=["x", "n"], pre="x == 0 and n >= 0", guard="x < n",
            branches=[dict(updates={"x": "x+1"})], post="x == n")


class FrozenEvaluationTests(unittest.TestCase):
    def test_reserved_ids_and_coverage(self):
        cases = list(frozen.cases())
        self.assertEqual(Counter(s for s, _ in cases), {"extended-test": 9, "holdout": 33})
        self.assertEqual(len({c["name"] for _, c in cases}), 42)
        self.assertFalse(set(frozen.MANIFESTS) & set(m41.MANIFESTS))
        self.assertEqual(frozen.settings()["profiles"]["M6.3"], m63.experiment("dev")["profiles"]["M6.3"])
        self.assertEqual(frozen.settings(True)["profiles"].keys(), {"ice-dt"})
        self.assertIsNone(frozen.settings(True)["profiles"]["ice-dt"]["max_rounds"])

    def test_source_pin_and_manifest_pin(self):
        with patch.object(frozen, "SOURCE_SHA256", "invalid"), self.assertRaises(ValueError):
            frozen.settings()
        with patch.dict(frozen.MANIFESTS, {"holdout": "invalid"}), self.assertRaises(ValueError):
            frozen.settings()

    def test_adapters_and_exported_proofs(self):
        loop = model.parse_loop(SPEC)
        item = m41.Input("single", "example", "", "unclassified", SPEC)
        for p in ("M6.3", "spacer", "ice-dt"):
            row = frozen.evaluate((item, p))
            self.assertEqual(row["status"], "PROVED")
            counts = Counter()
            validate(loop, row, counts)
            self.assertEqual(counts["verification_queries"], 0 if p == "spacer" else 3)
            with self.assertRaises(ValueError):
                validate(loop, dict(row, elapsed_ms=10001), counts)
            if p != "spacer":
                with self.assertRaises(ValueError):
                    validate(loop, dict(row, invariant="False"), counts)

    def test_transport_is_separately_verified(self):
        case = dict(target="x", source="n", new_name="s")
        for h in (-3, 2):
            loop = generate_verified(SPEC, Shear("x", "n", h, "s")).variant
            text = transport(case, h, "x <= n")
            self.assertEqual(set(verify_proof(loop, text).values()), {"unsat"})
            with self.assertRaises(ValueError):
                verify_proof(loop, transport(case, h, "x < n"))

    def test_metrics_do_not_credit_errors_or_orphan_rewrites(self):
        def entry(status, label="safe"):
            return {"verdict": label, "test": dict(status=status, elapsed_ms="50", reason="test")}
        rows = {("s", "a", ""): entry("PROVED"), ("s", "a", "3"): entry("UNKNOWN"),
                ("s", "b", ""): entry("UNKNOWN"), ("s", "b", "3"): entry("PROVED"),
                ("s", "c", ""): entry("VIOLATED", "unsafe")}
        result = metrics(rows, "test")
        self.assertEqual(result["retained"], "0/1 (0.00%)")
        self.assertEqual((result["extra"], result["decided"], result["unsafe"]), (1, 3, 1))
        self.assertEqual(result["coverage"], "2/4 (50.00%)")

    def test_tampered_csv_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            suites.dump(root / "equivalence.json", [])
            path = root / "results.csv"
            path.write_text("split,case,coefficient,profile\n", encoding="utf-8")
            suites.dump(root / "config.json", dict(frozen.settings(), workers=1,
                        csv_sha256=m41.digest(path), equivalence_sha256=m41.digest(root / "equivalence.json")))
            load(root, [])
            path.write_text("changed", encoding="utf-8")
            with self.assertRaises(ValueError):
                load(root, [])

    def test_formal_variants(self):
        profiles = variant.profiles()
        self.assertEqual(len(set(catalog.METHODS.values())), len(catalog.METHODS))
        self.assertEqual(profiles["LoopInv"], frozen.settings()["profiles"]["M6.3"])
        self.assertEqual(profiles["LoopInv (Affine Relations)"], dict(profiles["LoopInv"], phase_equalities=False))
        for name in profiles:
            self.assertEqual(variant.solve(SPEC, name)["status"], "PROVED")
        self.assertTrue(all(k.startswith("LoopInv") for k in profiles))
