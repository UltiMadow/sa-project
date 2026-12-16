import io
import json
import unittest
from contextlib import redirect_stdout
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import z3

from evaluation import periodic_report, reachability, scheduling
from loopinv import periodic, verify
from loopinv.challenge import verify_proof
from loopinv.ice import Budget, Counterexample, SearchStopped
from loopinv.model import load_loop, parse_loop, read_spec
from loopinv.periodic import PeriodicGuide, proposals
from loopinv.synthesis import obligations, synthesize, verify as check_candidate
from loopinv.trace import check_trace

EXAMPLE = Path(__file__).resolve().parents[1] / "examples" / "periodic_counter.json"


class PeriodicTests(unittest.TestCase):
    def test_cli_and_global_guard_bound(self):
        with redirect_stdout(io.StringIO()) as out:
            verify.main([str(EXAMPLE), "--method", "periodic"])
        result = json.loads(out.getvalue())
        self.assertEqual(result["status"], "PROVED")
        data = result["periodic"]
        self.assertTrue(data["proved"])
        self.assertEqual(data["partitions"][0]["cycles"], [[2, 1]])
        self.assertIn("x - 2*y == -1", result["invariant"])
        self.assertIn("x <= 2000000", result["invariant"])
        verify_proof(load_loop(EXAMPLE), result["invariant"])

    def test_branch_grammar_and_support_limits(self):
        spec = read_spec(EXAMPLE)
        for test in ("x % 0 == 0", "x % -1 == 0", "x % y == 1", "x*y % 3 == 0"):
            with self.assertRaises(ValueError):
                parse_loop(dict(spec, branches=[dict(when=test, updates={})]))
        for field in ("pre", "post", "guard", "exit"):
            with self.assertRaises(ValueError):
                parse_loop(dict(spec, **{field: "x % 2 == 1"}))
        long_cycle = parse_loop(dict(spec, branches=[dict(when="x % 97 == 0", updates={"x": "x+1"})]))
        budget = Budget(2000)
        self.assertEqual(proposals(long_cycle, budget), ([], []))
        self.assertEqual(budget.queries["generation"], 0)
        with self.assertRaises(ValueError):
            synthesize(long_cycle, periodic=True)

    def test_negative_states_and_exported_bound(self):
        loop = parse_loop(dict(read_spec(EXAMPLE), pre="x == -4 and y == -2"))
        pool, _ = proposals(loop, Budget(2000))
        verify_proof(loop, " and ".join(c.display(loop.names) for c in pool))
        for point in [(-4, -2), (-3, -1), (-3, 0), (2000002, 1000001)]:
            for c in pool:
                encoded = z3.simplify(c.encode(tuple(map(z3.IntVal, point))))
                self.assertEqual(c.holds(point), z3.is_true(encoded))
            self.assertEqual(all(c.holds(point) for c in pool), point in [(-4, -2), (-3, -1)])

    def test_unsafe_periodic_case_is_replayed(self):
        loop = parse_loop(dict(read_spec(EXAMPLE), guard="x < 12", post="y == 7"))
        r = verify.solve(loop, "periodic")
        self.assertEqual(r["status"], "VIOLATED")
        self.assertFalse(r["periodic"]["proved"])
        self.assertEqual(r["trace"]["depth"], 12)
        check_trace(loop, r["trace"])

    def test_positive_and_unreachable_cycles(self):
        edges = [(0, 1, (1,)), (1, 0, (-1,)), (2, 2, (9,))]
        self.assertEqual(periodic._envelope(edges, {0: 0}, (1,), 3), {0: 0, 1: 1})
        self.assertEqual(periodic._envelope(edges + [(1, 0, (0,))], {0: 0}, (1,), 3), {})
        self.assertEqual(periodic._envelope(edges, {1: 3, 0: 0}, (1,), 3), {0: 2, 1: 3})

    def test_prefix_witness_replay_and_inclusive_bound(self):
        cases = [c for c in reachability.load("aeval") if c["name"] in ("split_21_b", "split_32_b")]
        self.assertEqual(len(cases), 2)
        for case in cases:
            loop = reachability.parse(case["spec"])
            r = verify.solve(loop, "periodic", max_depth=10)
            self.assertEqual(r["status"], "VIOLATED")
            self.assertEqual(r["trace"]["source"], "periodic-prefix")
            self.assertEqual(r["depth"], 10)
            check_trace(loop, r["trace"])
            row = dict(r, trace=json.dumps(r["trace"]), periodic=json.dumps(r["periodic"]),
                       piecewise=json.dumps(r["piecewise"]))
            periodic_report.check_attempt(row)
            with self.assertRaises(ValueError):
                periodic_report.check_attempt(dict(row, trace=""))
            r["trace"]["states"][3][0] += 1
            with self.assertRaises(ValueError):
                check_trace(loop, r["trace"])
            # No premature witness at depth 9, and proof search remains available.
            pool, _ = proposals(loop, Budget(1500), trace_depth=9)
            self.assertIsInstance(pool[0], periodic.PrefixTail)
            self.assertIsNotNone(check_candidate(loop, obligations(loop, pool), Budget(1500)))

    def test_ice_removes_conflicting_clause_and_falls_back(self):
        loop = load_loop(EXAMPLE)
        guide = PeriodicGuide()
        search = SimpleNamespace(loop=loop, history=[Counterexample("initialization", (0, 0)),
                                                     Counterexample("exit", (2000000, 0))])
        initial = guide.probe(search, Budget(1500))
        self.assertIsNotNone(initial)
        search.history.append(Counterexample("preservation", (0, 0), (1, 9)))
        smaller = guide.probe(search, Budget(1500))
        self.assertLess(len(smaller), len(initial))
        search.history.append(Counterexample("preservation", (1, 9), (2, 10)))
        self.assertIsNone(guide.probe(search, Budget(1500)))
        self.assertEqual(guide.stats["stop"], "no separator")
        guide = PeriodicGuide()
        with patch.object(periodic, "proposals", side_effect=SearchStopped("slice expired")):
            self.assertIsNone(guide.probe(search, Budget(1500)))
        self.assertEqual(guide.stats["stop"], "slice expired")

    def test_nonperiodic_keeps_piecewise_proof(self):
        loop = load_loop(EXAMPLE.with_name("piecewise_window.json"))
        r = verify.solve(loop, "periodic")
        self.assertEqual(r["periodic"]["generation_queries"], 0)
        self.assertFalse(r["periodic"]["proved"])
        self.assertTrue(r["piecewise"]["proved"])
        verify_proof(loop, r["invariant"])
        self.assertNotIn("periodic", verify.solve(loop, "piecewise"))

    def test_original_transition_rejects_tail_escape_and_prefix_cap(self):
        case = next(c for c in reachability.load("aeval") if c["name"] == "split_32_a")
        loop = reachability.parse(case["spec"])
        pool, parts = proposals(loop, Budget(2000))
        self.assertEqual(parts[0]["prefix"], 21)
        self.assertEqual(parts[0]["frontier"], 2)
        with patch.object(periodic, "MAX_PREFIX", 5):
            self.assertEqual(proposals(loop, Budget(2000)), ([], []))
        self.assertTrue(pool[0].holds((11, 22, 1, 1)))
        self.assertFalse(pool[0].holds((11, 22, -1, 1)))
        jump = z3.And(loop.state[0] > 1000, loop.next_state[2] == -1)
        changed = replace(loop, transition=z3.Or(loop.transition, jump))
        feedback = check_candidate(changed, obligations(changed, pool), Budget(2000))
        self.assertEqual(feedback.phase, "preservation")

    def test_development_proofs_and_selection_audit(self):
        cases = [c for c in reachability.load("aeval")
                 if c["family"] == "periodic-guard" and c["name"].endswith("_a")]
        self.assertEqual(len(cases), 10)
        for case in cases:
            with self.subTest(name=case["name"]):
                loop = reachability.parse(case["spec"])
                r = verify.solve(loop, "periodic")
                self.assertEqual(r["status"], "PROVED")
                self.assertTrue(r["periodic"]["proved"])
                verify_proof(loop, r["invariant"])
                row = dict(r, periodic=json.dumps(r["periodic"]), piecewise=json.dumps(r["piecewise"]))
                periodic_report.check_attempt(row)
                with self.assertRaises(ValueError):
                    periodic_report.check_attempt(dict(row, invariant="True"))
                with self.assertRaises(ValueError):
                    periodic_report.check_attempt(dict(row, ice_queries=0))

    def test_pairing_and_limits(self):
        config = scheduling.settings("dev", [], compare_periodic=True)
        self.assertEqual(list(config["profiles"]), ["piecewise", "periodic"])
        self.assertEqual((config["timeout_ms"], config["ice_ms"], config["extension_ms"]), (10000, 2000, 0))
        self.assertNotIn("periodic", scheduling.settings("dev", [], compare_piecewise=True))
