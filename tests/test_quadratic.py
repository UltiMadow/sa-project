import io
import json
import unittest
from contextlib import redirect_stdout
from dataclasses import replace
from itertools import product
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import z3

from evaluation import quadratic_report, reachability, scheduling
from loopinv import quadratic as q, verify
from loopinv.challenge import verify_proof
from loopinv.congruence import InvariantParser
from loopinv.ice import Budget, Counterexample, Predicate, SearchStopped
from loopinv.model import load_loop, parse_loop, read_spec
from loopinv.synthesis import obligations, synthesize, verify as verify_candidate
from loopinv.trace import check_trace

EXAMPLE = Path(__file__).resolve().parents[1]/"examples"/"quadratic_counter.json"


def as_row(r):
    return dict(r, **{key: json.dumps(r[key]) for key in scheduling.GUIDES})


class QuadraticTests(unittest.TestCase):
    def test_cli_phase_boundary_and_certificate(self):
        with redirect_stdout(io.StringIO()) as stream:
            verify.main([str(EXAMPLE), "--method", "quadratic"])
        r = json.loads(stream.getvalue())
        self.assertEqual(r["status"], "PROVED")
        self.assertTrue(r["quadratic"]["proved"])
        self.assertIn("x + 2*sum == (x)**2", r["invariant"])
        parts = r["quadratic"]["partitions"][0]
        self.assertEqual(parts["kind"], "quadratic")
        self.assertEqual([p["length"] for p in parts["phases"]], [22, None])
        self.assertEqual(parts["phases"][1]["start"], [22, 231, 0])
        verify_proof(load_loop(EXAMPLE), r["invariant"])
        with self.assertRaises(ValueError):
            verify_proof(load_loop(EXAMPLE), r["invariant"].replace("2*sum", "3*sum"))

    def test_quadratic_crossings_match_concrete_steps(self):
        # Check linear, convex, concave and double-root cases including negative roots.
        for x, d, a in product(range(-9, 1), range(-7, 8), range(-5, 6)):
            first = q._duration((Predicate((1,), 0),), (x,), (d,), (a,))
            brute = next((k for k in range(1, 100) if x + d*k + a*k*(k-1)//2 > 0), None)
            self.assertEqual(first, brute, (x, d, a))
        n = 10**24+37
        self.assertEqual(q._duration((Predicate((1,), n*(n-1)//2),), (0,), (0,), (1,)), n+1)

    def test_nonunit_descending_clock_and_negative_square(self):
        loop = parse_loop(dict(variables=["x", "y"], pre="x == 7 and y == -3", guard="True",
                               branches=[dict(updates={"x": "x-2", "y": "y+x"})],
                               exit="x <= -100", post="y <= 0"))
        (candidate,), _ = q.proposals(loop, Budget(1500))
        text = candidate.display(loop.names)
        self.assertIn("% 2", text)
        self.assertIn("-1*(x)**2", text)
        verify_proof(loop, text)
        for n in range(55):
            p = (7-2*n, -3+7*n-n*(n-1))
            self.assertTrue(candidate.holds(p))
            self.assertFalse(candidate.holds((p[0], p[1]+1)))
            self.assertFalse(candidate.holds((p[0]-1, p[1])))
            self.assertTrue(z3.is_true(z3.simplify(candidate.encode(tuple(map(z3.IntVal, p))))))

    def test_hidden_clock_in_equivalent_programs(self):
        # Both variables have nonzero second differences after the shear.
        for c in (-3, -1, 1, 3):
            with self.subTest(coefficient=c):
                loop = parse_loop(dict(variables=["x", "s"], pre=f"x==1 and s=={c}",
                                       guard=f"s-({c})*x < 1000", post=f"x >= s-({c})*x",
                                       branches=[dict(updates={"x": f"x+s-({c})*x",
                                                               "s": f"s+1+({c})*(s-({c})*x)"})]))
                (candidate,), info = q.proposals(loop, Budget(1500))
                self.assertEqual(info[0]["kind"], "quadratic")
                phase = info[0]["phases"][0]
                self.assertEqual(phase["length"], 1000)
                self.assertIn("s", phase["clock"])
                self.assertIn("x", phase["clock"])
                verify_proof(loop, candidate.display(loop.names))

    def test_large_sheared_vc_and_concrete_countermodel(self):
        # Large terminal points used to make independent replay unpredictable.
        loop = parse_loop(dict(variables=["x", "s"], pre="x==1 and s==-3",
                               guard="3*x+s < 100000", post="x >= 3*x+s",
                               branches=[dict(updates={"x": "4*x+s", "s": "-9*x-2*s+1"})]))
        r = verify.solve(loop, "quadratic")
        self.assertTrue(r["quadratic"]["proved"])
        self.assertEqual(set(verify_proof(loop, r["invariant"]).values()), {"unsat"})
        with self.assertRaisesRegex(ValueError, "counterexample"):
            verify_proof(loop, r["invariant"].replace("4999950001", "4999950000"))
        pool, _ = q.proposals(loop, Budget(1500))
        altered = replace(loop, postcondition=z3.BoolVal(False))
        e = verify_candidate(altered, obligations(altered, pool), Budget(1500), squares=True)
        self.assertEqual(e.phase, "exit")
        self.assertEqual(e.state, (4999950001, -14999750003))

    def test_square_grammar_is_certificate_only(self):
        loop = load_loop(EXAMPLE)
        parser = InvariantParser(loop.names)
        for text in ("sum == x**3", "sum == x**2.0", "sum == x*x", "sum == x*y",
                     "sum == x*(x)**2", "sum == (x**2)**2", "sum == abs(x)**2", "sum <= x**2"):
            with self.assertRaises(ValueError):
                parser.boolean(parser.parse(text, "invariant"), loop.state)
        for field in ("pre", "guard", "exit", "post"):
            with self.assertRaises(ValueError):
                parse_loop(dict(read_spec(EXAMPLE), **{field: "x + 2*sum == x**2"}))
        with self.assertRaises(ValueError):
            parse_loop(dict(read_spec(EXAMPLE), branches=[dict(updates={"sum": "x**2"})]))

    def test_missed_nondeterministic_transition_refutes_proposal(self):
        loop = load_loop(EXAMPLE)
        pool, _ = q.proposals(loop, Budget(1000))
        jump = z3.And(loop.state[0] == 32, loop.next_state[0] == 1000000, loop.next_state[2] == 0)
        altered = replace(loop, transition=z3.Or(loop.transition, jump))
        e = verify_candidate(altered, obligations(altered, pool), Budget(1500))
        self.assertEqual(e.phase, "preservation")
        search = SimpleNamespace(loop=loop, history=[Counterexample("initialization", (0, 0, 0)), e])
        guide = q.QuadraticGuide()
        self.assertIsNone(guide.probe(search, Budget(1500)))
        self.assertEqual(guide.stats["stop"], "no separator")

    def test_wrong_postcondition_produces_checked_witness(self):
        loop = parse_loop(dict(read_spec(EXAMPLE), exit="x == 23", post="hits == 0"))
        r = verify.solve(loop, "quadratic")
        self.assertEqual(r["status"], "VIOLATED")
        self.assertEqual(r["trace"]["depth"], 23)
        self.assertFalse(r["quadratic"]["proved"])
        check_trace(loop, r["trace"])

    def test_unsupported_entry_and_budget_fallback(self):
        for pre in ("x==0 and sum==0", "x==0 and sum==0 and 0<=hits<=1", "x==0 and sum==0 and 0<hits<1"):
            loop = parse_loop(dict(read_spec(EXAMPLE), pre=pre))
            self.assertEqual(q.proposals(loop, Budget(500)), ([], []))
        loop = load_loop(EXAMPLE)
        with self.assertRaises(ValueError):
            synthesize(loop, quadratic=True)
        search = SimpleNamespace(loop=loop, history=[Counterexample("initialization", (0, 0, 0))]*2)
        with patch.object(q, "proposals", side_effect=SearchStopped("slice expired")):
            guide = q.QuadraticGuide()
            self.assertIsNone(guide.probe(search, Budget(1500)))
            self.assertEqual(guide.stats["stop"], "slice expired")
        with patch.object(q, "MAX_PHASES", 1):
            _, parts = q.proposals(loop, Budget(1500))
            self.assertEqual(parts[0]["kind"], "feedback")

    def test_existing_profiles_and_guide_order(self):
        loop = load_loop(EXAMPLE.with_name("stride_reset.json"))
        self.assertNotIn("quadratic", verify.solve(loop, "stride"))
        r = verify.solve(loop, "quadratic")
        self.assertTrue(r["stride"]["proved"])
        self.assertFalse(r["quadratic"]["proved"])
        self.assertEqual(r["quadratic"]["generation_queries"], 0)
        cfg = scheduling.settings("dev", [], compare_quadratic=True)
        self.assertEqual(list(cfg["profiles"]), ["stride", "quadratic"])
        self.assertEqual((cfg["timeout_ms"], cfg["ice_ms"], cfg["extension_ms"]), (10000, 2000, 0))
        self.assertNotIn("quadratic", scheduling.settings("dev", [], compare_stride=True))

    def test_feedback_and_trajectory_proofs(self):
        expected = {4: "quadratic", 29: "quadratic", 34: "affine", 36: "feedback", 37: "affine", 39: "feedback"}
        cases = {c["name"]: c for c in reachability.load("aeval")}
        for number, kind in expected.items():
            with self.subTest(number=number):
                loop = reachability.parse(cases[f"split_{number:02d}_a"]["spec"])
                r = verify.solve(loop, "quadratic")
                self.assertEqual(r["status"], "PROVED")
                info = quadratic_report.check_attempt(as_row(r))
                self.assertTrue(info["proved"])
                self.assertEqual(info["partitions"][0]["kind"], kind)
                verify_proof(loop, r["invariant"])
                if kind == "feedback":
                    self.assertIn(" or ", r["invariant"])
                else:
                    self.assertEqual("**2" in r["invariant"], kind == "quadratic")

    def test_audit_rejects_changed_source_and_phase(self):
        r = verify.solve(load_loop(EXAMPLE), "quadratic")
        row = as_row(r)
        with self.assertRaises(ValueError):
            quadratic_report.check_attempt(dict(row, invariant="True"))
        phases = r["quadratic"]["partitions"][0]["phases"]
        phases[0]["length"] -= 1
        with self.assertRaises(ValueError):
            quadratic_report.check_attempt(as_row(r))
        phases[0]["length"] += 1
        r["quadratic"]["partitions"][0]["kind"] = "affine"
        with self.assertRaises(ValueError):
            quadratic_report.check_attempt(as_row(r))
