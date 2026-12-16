import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from evaluation import falsification, frozen, pinned, synthetic
from evaluation.falsification_report import validate
from loopinv import m41
from loopinv.benchmark import read_manifest
from loopinv.model import parse_loop
from loopinv.verify import BMC, RECOVER, solve


class FalsificationTests(unittest.TestCase):
    def test_regenerate_and_check_references_without_evaluating_held_programs(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            synthetic.generate(root)
            self.assertEqual((root / "manifest.json").read_bytes(),
                             (synthetic.ROOT / "manifest.json").read_bytes())
            templates = []
            for split, count, safe in [("dev", 45, 7), ("test", 25, 3)]:
                cases = synthetic.load_cases(split, root=root)
                refs = synthetic.load_cases(split, references=True, root=root)
                self.assertEqual((len(cases), len(refs)), (count, count))
                self.assertEqual({c["name"] for c in cases}, refs.keys())
                self.assertEqual(sum("invariant" in r for r in refs.values()), safe)
                self.assertTrue(all("trace" not in c and "expected" not in c for c in cases))
                templates.append({c["template"] for c in cases})
            self.assertFalse(templates[0] & templates[1])
            (root / "dev.json").write_text("[]")
            with self.assertRaises(ValueError):
                synthetic.load_cases("dev", root=root)

    def test_only_development_runs_and_no_labels(self):
        cases = list(falsification.inputs("dev"))
        self.assertEqual(len(cases), 45)
        self.assertTrue(all(c.name.startswith("dev_") and c.expected == "" for c in cases))
        with self.assertRaises(ValueError):
            list(falsification.inputs("test"))

    def test_shorter_path_exits_early_without_requiring_continuation(self):
        loop = parse_loop(dict(variables=["i"], pre="i == 0", guard="i < 1",
                               branches=[dict(updates={"i": "i+1"})], post="False"))
        synthetic.exclude_shorter(loop, 1)
        with self.assertRaises(ValueError):
            synthetic.exclude_shorter(loop, 10)

    def test_existing_short_trace_query_is_recovered(self):
        _, cases = read_manifest(m41.MANIFESTS["core"])
        case = next(c for c in cases if c["name"] == "code2inv_106")
        loop = parse_loop(case["spec"])
        # Different valid SMT models can already connect the ICE graph before
        # the linear learner runs. Check the live witness, then isolate its fallback.
        result = solve(loop, RECOVER)
        self.assertEqual(result["status"], "VIOLATED")
        self.assertIn(result["trace"]["source"], ("ice-graph", "short-trace"))
        self.assertEqual(result["trace"]["depth"], 1)
        validate(loop, dict(result, trace=json.dumps(result["trace"]), profile=RECOVER,
                            split="core", case="code2inv_106", coefficient=""), True, None)
        with patch("loopinv.adaptive.find_path", return_value=None):
            result = solve(loop, RECOVER)
        self.assertEqual(result["status"], "VIOLATED")
        self.assertEqual(result["trace"]["source"], "short-trace")
        self.assertEqual(result["trace"]["depth"], 1)
        row = dict(result, trace=json.dumps(result["trace"]), profile=RECOVER,
                   split="core", case="code2inv_106", coefficient="")
        validate(loop, row, True, None)
        with self.assertRaises(ValueError):
            validate(loop, row, False, None)

    def test_reject_unfounded_minimality(self):
        case = next(c for c in synthetic.load_cases("dev") if c["family"] == "shallow")
        loop = parse_loop(case["spec"])
        answer = solve(loop, BMC)
        row = dict(answer, trace=json.dumps(answer["trace"]), profile=BMC)
        depth = answer["trace"]["depth"]
        validate(loop, row, True, depth)
        with self.assertRaises(ValueError):
            validate(loop, row, True, depth + 1)
        with self.assertRaises(ValueError):
            validate(loop, dict(row, last_unsat=-2), True, depth)

    def test_live_measurement_cannot_silently_use_development_source(self):
        with patch.object(frozen, "fingerprint", return_value="modified"), self.assertRaises(ValueError):
            frozen.run(Path("unused"), 1)
        self.assertEqual(frozen.settings()["source_sha256"], pinned.SOURCE_SHA256)
