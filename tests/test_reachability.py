import io
import json
import subprocess
import tempfile
import unittest
from collections import Counter
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

import z3

from evaluation import aeval, deep, isolated
from evaluation import reachability as run
from evaluation.reachability_case import main
from evaluation.reachability_report import validate
from loopinv import m41, model
from loopinv.trace import check_trace


SAFE = """
(declare-rel inv (Int Int))
(declare-var i0 Int)
(declare-var y0 Int)
(declare-var i1 Int)
(declare-var y1 Int)
(declare-rel fail ())
(rule (inv 0 0))
(rule (=> (and (inv i0 y0) (= i1 (+ i0 1))
          (= y1 (ite (< i1 3) (+ y0 2) (mod y0 3)))) (inv i1 y1)))
(rule (=> (and (inv i0 y0) (= i0 3) (not (= y0 1))) fail))
(query fail)
"""

UNSAFE = """
(set-logic HORN)
(declare-fun inv (Int Int) Bool)
(assert (=> true (inv 0 0)))
(assert (forall ((y0 Int) (i1 Int) (i0 Int))
    (=> (and (inv i0 y0) (= i1 (+ i0 1))) (inv i1 y0))))
(assert (forall ((i0 Int) (y0 Int))
    (=> (and (inv i0 y0) (= i0 2) (= y0 0)) false)))
(check-sat)
"""


class ImportTests(unittest.TestCase):
    def test_fixedpoint_fact_dependency_and_mod_update(self):
        spec, loop, checks = aeval.convert(SAFE, False)
        self.assertEqual(set(checks.values()), {"unsat"})
        self.assertEqual(spec["format"], "aeval-smt")
        self.assertEqual(loop.syntax.updates, ())
        self.assertIsNone(loop.deltas)
        self.assertEqual(run.solve(loop, run.BMC, max_depth=4)["status"], "UNKNOWN")
        alt = run.parse(spec)
        i, y = alt.state
        ni, ny = alt.next_state
        self.assertEqual(aeval.query(z3.And(alt.transition, i == 2, y == 4, z3.Or(ni != 3, ny != 1))),
                         "unsat")

    def test_horn_quantifier_order_stuttering_and_explicit_observation(self):
        spec, loop, _ = aeval.convert(UNSAFE, True)
        self.assertNotIn("format", spec)
        result = run.solve(loop, run.BMC, max_depth=2)
        self.assertEqual(result["trace"]["states"], [[0, 0], [1, 0], [2, 0]])
        check_trace(model.parse_loop(spec), result["trace"])
        self.assertEqual(run.solve(loop, run.BMC, max_depth=1)["status"], "UNKNOWN")

    def test_three_independent_equivalence_checks(self):
        spec, original, _ = aeval.convert(UNSAFE, True)
        for delta in [dict(pre="True"), dict(guard="False"), dict(exit="False"), dict(post="True")]:
            with self.subTest(delta=delta), self.assertRaises(ValueError):
                aeval.validate(aeval.relations(original), model.parse_loop(dict(spec, **delta)))

    def test_unsupported_input_fails_closed(self):
        for source in [SAFE.replace("(query fail)", ""), SAFE.replace("(+ i0 1)", "(+ i1 1)"),
                       SAFE.replace("(inv 0 0)", "(inv i0 0)")]:
            with self.assertRaises(ValueError):
                aeval.convert(source, False)

    def test_negative_euclidean_division_and_condition(self):
        text = SAFE.replace("(< i1 3)", "(= (div (- i1 2) 2) (- 1))")
        _, loop, _ = aeval.convert(text, False)
        self.assertEqual(aeval.query(z3.And(loop.precondition, loop.transition, loop.next_state[1] != 2)),
                         "unsat")

    def test_renaming_is_checked_semantically(self):
        spec, loop, _ = aeval.convert(UNSAFE, True)
        other = model.parse_loop(dict(variables=["v", "u"], pre="u == 0 and v == 0", guard="True",
                                      branches=[dict(updates={"u": "u+1"})], exit="u == 2", post="v != 0"))
        index = aeval.Index()
        self.assertIsNone(index.add("one", loop))
        self.assertEqual(index.add("two", other), "one")
        self.assertIsNone(index.add("three", model.parse_loop(dict(spec, guard="i < 2"))))

    def test_frozen_inputs_and_no_family_leakage(self):
        dev = run.load("aeval")
        held = run.load("aeval", "test.json")
        self.assertEqual((len(dev), len(held)), (72, 36))
        self.assertFalse({c["family"] for c in dev} & {c["family"] for c in held})
        self.assertEqual(Counter(c["pair"] for c in dev + held), {i: 2 for i in range(1, 55)})
        self.assertEqual(len({c["name"] for c in dev + held}), 108)
        for row in run.load("aeval", "selection.json"):
            self.assertEqual({row[f] for f in ("entry_mismatch", "step_mismatch", "bad_overlap")}, {"unsat"})
            for item in row["records"]:
                self.assertEqual(item["checks"], dict(initial="unsat", step="unsat", bad="unsat"))
                self.assertIsNone(item["duplicate_of"])
        self.assertTrue(all("expected" not in c for c in dev))

    def test_bad_source_archive_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)
            (path / "aeval-unsafe.zip").write_bytes(b"tampered")
            with self.assertRaises(ValueError):
                aeval.files("aeval-unsafe", path)


class DepthTests(unittest.TestCase):
    def test_reproduce_48_cases_and_proofs(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)
            deep.generate(path)
            self.assertEqual((path / "manifest.json").read_bytes(), (deep.ROOT / "manifest.json").read_bytes())
            self.assertEqual(Counter(c["scale"] for c in run.load("deep")), {d: 8 for d in deep.DEPTHS})
            refs = run.load("deep", "references.json")
            self.assertEqual(sum("segments" in v for v in refs.values()), 24)

    def test_reject_shorter_exit_wrong_branch_or_bad_depth(self):
        spec = next(c["spec"] for c in run.load("deep") if c["name"] == "reset_100000_b")
        ref = run.load("deep", "references.json")["reset_100000_b"]
        for bad_spec, bad_ref in [(dict(spec, guard="x < 500"), ref), (spec, dict(ref, depth=100001)),
                                  (spec, dict(ref, segments=[[100000, 1, [1, 1]]])),
                                  (dict(spec, post="True"), ref)]:
            with self.assertRaises(ValueError):
                deep.verify_reference(bad_spec, bad_ref)

    def test_independent_shortest_depth_and_label_checks(self):
        spec = next(c["spec"] for c in run.load("deep") if c["name"] == "linear_100_b")
        loop = run.parse(spec)
        item = m41.Input("linear", "test", "", "", spec)
        row = run.evaluate((item, run.BMC), archive=None)
        self.assertEqual(validate(loop, row, "VIOLATED", 100), 100)
        for wrong in [dict(row, last_unsat=0), dict(row, trace=""), dict(row, elapsed_ms=10001)]:
            with self.assertRaises(ValueError):
                validate(loop, wrong, "VIOLATED", 100)
        with self.assertRaises(ValueError):
            validate(loop, row, "PROVED")
        with self.assertRaises(ValueError):
            validate(loop, row, "VIOLATED", 101)

    def test_crashed_solver_or_watchdog_cannot_claim_a_decision(self):
        item = m41.Input("linear", "test", "", "", {})
        with redirect_stderr(io.StringIO()):
            with patch("evaluation.isolated.subprocess.run", return_value=subprocess.CompletedProcess(
                    [], -11, stdout="", stderr="native failure")):
                row = isolated.guarded((item, run.SPACER), archive="")
                self.assertEqual(row["status"], "ERROR")
                self.assertIn("-11", row["reason"])
            with patch("evaluation.isolated.subprocess.run", side_effect=subprocess.TimeoutExpired([], 20)):
                self.assertEqual(isolated.guarded((item, run.BASE), archive="")["status"], "ERROR")

    def test_cli_roundtrip_and_dev_only(self):
        with tempfile.TemporaryDirectory() as tmp:
            cert = str(Path(tmp) / "trace.json")
            with redirect_stdout(io.StringIO()):
                main(["deep", "linear_100_b", "--method", "bmc", "--trace-out", cert])
                main(["deep", "linear_100_b", "--check-trace", cert])
            self.assertEqual(json.loads(Path(cert).read_text())["depth"], 100)
            with redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
                main(["aeval", "split_14_b", "--show"])
