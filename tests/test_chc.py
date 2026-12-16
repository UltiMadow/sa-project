"""End-to-end tests on hand-written formulas. No external benchmark cache needed."""

import io
import json
import unittest
from contextlib import redirect_stdout
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import z3

from loopinv.chc import UnsupportedCHC, check_equivalence, load_chc, parse_chc
from loopinv.ice import Budget, SearchStopped
from loopinv.relational import relational_loop, symbols
from loopinv.trace import check_trace, program_digest
from loopinv.verify import BMC, main, solve


EXAMPLES = Path(__file__).resolve().parents[1] / "examples"
SAFE = EXAMPLES / "relational_safe.smt2"
UNSAFE = EXAMPLES / "relational_unsafe.smt2"
DECL = "(declare-fun P (Int) Bool)\n"
BAD = "(assert (=> (P 3) false))\n"


def holds(formula, variables, values):
    pairs = zip(variables, map(z3.IntVal, values), strict=True)
    return z3.is_true(z3.simplify(z3.substitute(formula, *pairs)))


def edge(loop, before, after):
    return holds(z3.And(loop.guard, loop.transition), loop.state + loop.next_state, before + after)


def cli(*args):
    out = io.StringIO()
    with redirect_stdout(out):
        main(list(map(str, args)))
    return json.loads(out.getvalue())


class RelationalTests(unittest.TestCase):
    def test_interval_is_not_an_assignment(self):
        p = load_chc(SAFE)
        self.assertEqual(p.checks, dict(init="unsat", step="unsat", bad="unsat"))
        self.assertEqual([y for y in range(16) if edge(p.loop, (9,), (y,))], list(range(9, 15)))
        self.assertFalse(edge(p.loop, (10,), (10,)))
        self.assertFalse(p.loop.syntax.updates)
        self.assertIsNone(p.loop.deltas)
        result = solve(p.loop)
        self.assertEqual(result["status"], "PROVED")
        p.check_invariant(result["invariant"])
        for invariant, kind in (("x0 < 0", "init"), ("x0 <= 9", "step"), ("True", "bad")):
            with self.subTest(invariant=invariant), self.assertRaisesRegex(ValueError, kind):
                p.check_invariant(invariant)

    def test_step_bound_and_trace_tampering(self):
        p = parse_chc(SAFE.read_text().replace("x 14", "x 13"))
        self.assertEqual(solve(p.loop, BMC, max_depth=2)["status"], "UNKNOWN")
        trace = solve(p.loop, BMC, max_depth=3)["trace"]
        self.assertEqual(trace["depth"], 3)
        self.assertEqual(trace["states"][-1], [14])
        check_trace(p.loop, trace)
        trace["states"][1] = [7]
        with self.assertRaisesRegex(ValueError, "invalid branch"):
            check_trace(p.loop, trace)

    def test_each_step_gets_a_fresh_local(self):
        p = load_chc(UNSAFE)
        self.assertEqual(p.sinks, ("fail",))
        self.assertEqual(symbols(p.loop.transition), set(p.loop.state + p.loop.next_state))
        trace = solve(p.loop, BMC, max_depth=2)["trace"]
        states = [x for x, in trace["states"]]
        self.assertEqual(sorted(b-a for a, b in zip(states, states[1:])), [1, 2])
        load_chc(UNSAFE).check_trace(trace)
        self.assertTrue(edge(p.loop, (3,), (4,)))  # bad can be enabled alongside a transition

    def test_multiple_entries_branches_goals_and_parallel_assignments(self):
        p = parse_chc(DECL + """
            (assert (P 0)) (assert (P 8))
            (assert (forall ((x Int)) (=> (and (P x) (< x 5)) (P (+ x 1)))))
            (assert (forall ((x Int)) (=> (and (P x) (>= x 5)) (P (- x 2)))))
            (assert (=> (P 22) false))
            (assert (=> (P 6) false))""")
        self.assertEqual(p.describe()["clauses"], dict(init=2, step=2, bad=2))
        self.assertEqual(p.loop.deltas, ((1,), (-2,)))
        trace = solve(p.loop, BMC, max_depth=1)["trace"]
        self.assertEqual(trace["states"], [[8], [6]])
        self.assertEqual(trace["branches"], [2])
        trace["branches"] = [1]
        with self.assertRaises(ValueError):
            check_trace(p.loop, trace)

    def test_coupled_and_havoc_successors(self):
        p = parse_chc("""
            (declare-fun R (Int Int) Bool)
            (assert (forall ((x Int)) (R x x)))
            (assert (forall ((x Int) (y Int) (a Int) (b Int))
              (=> (and (R x y) (= (+ a b) (+ x y))) (R a b))))
            (assert (=> (R 1 0) false))""")
        self.assertTrue(holds(p.loop.precondition, p.loop.state, (2, 2)))
        self.assertFalse(holds(p.loop.precondition, p.loop.state, (2, 1)))
        self.assertTrue(edge(p.loop, (2, 2), (-1, 5)))
        self.assertFalse(edge(p.loop, (2, 2), (3, 2)))
        havoc = parse_chc(DECL + "(assert (P 0)) (assert (forall ((y Int)) (=> (P 0) (P y))))" + BAD)
        self.assertTrue(edge(havoc.loop, (0,), (1000,)))
        self.assertEqual(solve(havoc.loop, BMC, max_depth=1)["trace"]["depth"], 1)

    def test_mixed_branches_disable_assignment_hints(self):
        p = parse_chc(DECL + """
            (assert (P 0))
            (assert (forall ((x Int)) (=> (P x) (P (+ x 1)))))
            (assert (forall ((x Int) (y Int)) (=> (and (P x) (> y x)) (P y))))
            """ + BAD)
        self.assertFalse(p.loop.syntax.updates)
        self.assertEqual(solve(p.loop, "quadratic", max_depth=1)["status"], "VIOLATED")

    def test_bool_local_let_and_extended_integer_terms(self):
        p = parse_chc(DECL + """
            (assert (P 4))
            (assert (forall ((x Int) (b Bool))
              (let ((y (ite b (div x 2) (+ x 1)))) (=> (P x) (P y)))))
            (assert (forall ((x Int)) (=> (and (P x) (= (mod x 3) 2)) false)))""")
        self.assertTrue(edge(p.loop, (4,), (2,)))
        self.assertTrue(edge(p.loop, (4,), (5,)))
        self.assertFalse(edge(p.loop, (4,), (4,)))
        self.assertFalse(p.loop.syntax.property_exact)
        self.assertEqual(solve(p.loop, BMC, max_depth=1)["status"], "VIOLATED")

    def test_no_transition_and_empty_entry(self):
        empty = parse_chc(DECL + BAD)
        self.assertTrue(z3.is_false(empty.loop.precondition))
        empty.check_invariant("False")
        p = parse_chc(DECL + "(assert (P 3))" + BAD)
        self.assertEqual(solve(p.loop, BMC, max_depth=0)["trace"]["depth"], 0)

    def test_invalid_relations_rejected(self):
        x, y, k = z3.Ints("x y k")
        for pair, rel in [((x,), y == k), ((y,), y == k), ((y,), z3.Exists([k], y == k))]:
            with self.subTest(pair=pair), self.assertRaises(ValueError):
                relational_loop((x,), pair, x == 0, (rel,), x == 1)

    def test_equivalence_detects_dropped_constraints_and_branch_reordering(self):
        p = load_chc(SAFE)
        for field, bad, kind in (("precondition", z3.BoolVal(True), "init"),
                                 ("postcondition", z3.BoolVal(True), "bad"),
                                 ("transition", z3.Or(True), "step")):
            with self.subTest(field=field), self.assertRaisesRegex(ValueError, kind):
                check_equivalence(replace(p.loop, **{field: bad}), p.rules, Budget(5000))
        p = parse_chc(DECL + "(assert (=> (P 1) (P 2))) (assert (=> (P 2) (P 3)))" + BAD)
        altered = replace(p.loop, transition=z3.Or(*reversed(p.loop.transition.children())))
        with self.assertRaisesRegex(ValueError, "step"):
            check_equivalence(altered, p.rules, Budget(5000))


class BooleanStateTests(unittest.TestCase):
    def test_pure_boolean_havoc_is_exactly_two_values(self):
        p = parse_chc("""
            (declare-fun B (Bool) Bool)
            (assert (forall ((b Bool)) (B b)))
            (assert (forall ((b Bool) (c Bool)) (=> (B b) (B c))))
            (assert (forall ((b Bool)) (=> (B b) false)))""")
        self.assertEqual(p.sorts, ("Bool",))
        self.assertEqual(p.checks, dict(init="unsat", step="unsat", bad="unsat"))
        loop = p.loop
        for b in (-1, 0, 1, 2):
            valid = b in (0, 1)
            self.assertEqual(holds(loop.precondition, loop.state, (b,)), valid)
            self.assertEqual(holds(z3.Not(loop.postcondition), loop.state, (b,)), valid)
            for c in (-1, 0, 1, 2):
                self.assertEqual(edge(loop, (b,), (c,)), valid and c in (0, 1))
        self.assertEqual(solve(loop, BMC, max_depth=0)["status"], "VIOLATED")

    def test_mixed_invariant_on_original_arguments(self):
        p = load_chc(EXAMPLES / "mixed_flag_safe.smt2")
        self.assertEqual(p.sorts, ("Bool", "Int"))
        self.assertTrue(edge(p.loop, (0, 300), (1, -299)))
        self.assertFalse(edge(p.loop, (0, 300), (0, -299)))
        result = solve(p.loop, "quadratic")
        self.assertEqual(result["status"], "PROVED")
        p.check_invariant(result["invariant"])
        p.check_invariant("x0 == x1")
        for wrong, kind in (("x0 == 1", "init"), ("x0 == 0", "step"), ("True", "bad")):
            with self.subTest(wrong=wrong), self.assertRaisesRegex(ValueError, kind):
                p.check_invariant(wrong)

    def test_boolean_trace_and_tampering(self):
        path = EXAMPLES / "mixed_flag_unsafe.smt2"
        p = load_chc(path)
        self.assertEqual(solve(p.loop, BMC, max_depth=2)["status"], "UNKNOWN")
        trace = solve(p.loop, BMC, max_depth=3)["trace"]
        self.assertEqual(trace["states"], [[0, 0], [1, 1], [0, 2], [1, 3]])
        load_chc(path).check_trace(trace)
        for forged in (0, 2, -1, True):
            trace["states"][1][0] = forged
            with self.subTest(forged=forged), self.assertRaises(ValueError):
                p.check_trace(trace)

    def test_unprojected_witness_rejects_wrong_boolean(self):
        p = load_chc(EXAMPLES / "mixed_flag_unsafe.smt2")
        trace = solve(p.loop, BMC, max_depth=3)["trace"]
        trace["states"][1][0] = 0
        # Even if the compiled check is bypassed, require a native rule witness.
        with patch("loopinv.chc.check_trace"), self.assertRaisesRegex(ValueError, "witness"):
            p.check_trace(trace)

    def test_repeated_bits_and_mixed_slots(self):
        p = parse_chc("""
            (declare-fun P (Int Bool Bool) Bool)
            (assert (forall ((b Bool)) (P 7 b b)))
            (assert (forall ((i Int) (b Bool)) (=> (P i b b) (P (+ i 2) b (not b)))))
            (assert (=> (P 9 false true) false))""")
        self.assertFalse(holds(p.loop.precondition, p.loop.state, (7, 0, 1)))
        self.assertTrue(edge(p.loop, (7, 1, 1), (9, 1, 0)))
        self.assertFalse(edge(p.loop, (7, 1, 0), (9, 1, 0)))
        self.assertFalse(edge(p.loop, (7, 2, 2), (9, 2, 0)))
        p.check_trace(solve(p.loop, BMC, max_depth=1)["trace"])

    def test_local_choice_boolean_operations_and_fail_sink(self):
        p = parse_chc("""
            (declare-fun P (Bool Int) Bool)
            (declare-fun fail () Bool)
            (assert (P false 0))
            (assert (forall ((b Bool) (i Int) (k Bool))
              (=> (and (P b i) (or k b)) (P (xor b k) (+ i (ite k 2 1))))))
            (assert (=> (P true 3) fail))
            (assert (not fail))""")
        self.assertTrue(edge(p.loop, (0, 0), (1, 2)))
        self.assertFalse(edge(p.loop, (0, 0), (0, 1)))
        self.assertTrue(edge(p.loop, (1, 2), (1, 3)))
        self.assertTrue(edge(p.loop, (1, 2), (0, 4)))
        p.check_trace(solve(p.loop, BMC, max_depth=2)["trace"])

    def test_equivalence_rejects_omitted_bit_domain(self):
        p = parse_chc("""
            (declare-fun B (Bool) Bool)
            (assert (forall ((b Bool)) (B b)))
            (assert (forall ((b Bool) (c Bool)) (=> (B b) (B c))))
            (assert (=> (B true) false))""")
        x, = p.loop.state
        for field, altered in (("precondition", z3.BoolVal(True)),
                               ("transition", z3.Or(z3.And(x >= 0, x <= 1))),
                               ("postcondition", x == 0)):
            with self.subTest(field=field), self.assertRaisesRegex(ValueError, "CHC conversion"):
                check_equivalence(replace(p.loop, **{field: altered}), p.rules, Budget(5000))

    def test_cli_types_and_integer_compatibility(self):
        result = cli(EXAMPLES / "mixed_flag_safe.smt2")
        self.assertEqual(result["chc"]["sorts"], ["Bool", "Int"])
        self.assertEqual(result["chc_status"], "sat")
        self.assertEqual(cli(SAFE)["chc"]["sorts"], ["Int"])

    def test_expired_budget_stops_ice_encoding(self):
        from loopinv.ice import IceSearch, Predicate

        with self.assertRaises(SearchStopped):
            IceSearch([Predicate((1,), 0)], budget=Budget(0))


class MultiRelationTests(unittest.TestCase):
    def test_shared_invariant_specializes_by_location(self):
        p = load_chc(EXAMPLES / "multi_phase_safe.smt2")
        self.assertEqual(p.loop.names, ("pc", "x0", "x1"))
        self.assertEqual(p.describe()["step_rules"], [2, 3])
        self.assertEqual(p.layout.describe(), (
            dict(pc=0, relation="Ready", sorts=("Int",)),
            dict(pc=1, relation="Active", sorts=("Int", "Bool"))))
        p.check_invariant("pc == x0")
        result = solve(p.loop, "quadratic")
        self.assertEqual(result["status"], "PROVED")
        p.check_invariant(result["invariant"])
        for wrong, kind in (("pc == 1", "init"), ("pc == 0", "step"), ("True", "bad")):
            with self.subTest(wrong=wrong), self.assertRaisesRegex(ValueError, kind):
                p.check_invariant(wrong)

    def test_padding_is_canonical_and_never_carried_across_edges(self):
        p = load_chc(EXAMPLES / "multi_phase_unsafe.smt2")
        loop = p.loop
        self.assertTrue(holds(loop.precondition, loop.state, (0, 0, 0)))
        self.assertFalse(holds(loop.precondition, loop.state, (0, 0, 1)))
        self.assertTrue(edge(loop, (0, 5, 0), (1, 6, 1)))
        self.assertTrue(edge(loop, (1, 6, 1), (0, 6, 0)))
        self.assertFalse(edge(loop, (1, 6, 1), (0, 6, 1)))
        self.assertFalse(edge(loop, (0, 5, 1), (1, 6, 1)))
        self.assertFalse(edge(loop, (2, 5, 0), (1, 6, 1)))
        self.assertFalse(holds(z3.Not(loop.postcondition), loop.state, (1, 6, 1)))

    def test_trace_replays_on_original_locations_including_unused_slots(self):
        path = EXAMPLES / "multi_phase_unsafe.smt2"
        p = load_chc(path)
        self.assertEqual(solve(p.loop, BMC, max_depth=1)["status"], "UNKNOWN")
        trace = solve(p.loop, BMC, max_depth=2)["trace"]
        self.assertEqual(trace["states"], [[0, 0, 0], [1, 1, 1], [0, 1, 0]])
        self.assertEqual(trace["branches"], [1, 2])
        load_chc(path).check_trace(trace)
        for state in ([1, 1, 0], [0, 1, 1]):
            trace["states"][-1] = state
            with self.subTest(state=state), self.assertRaises(ValueError):
                p.check_trace(trace)
            with patch("loopinv.chc.check_trace"), self.assertRaisesRegex(ValueError, "witness"):
                p.check_trace(trace)

    def test_same_slot_can_change_sort_and_be_unconstrained(self):
        p = parse_chc("""
            (declare-fun A (Int) Bool)
            (declare-fun B (Bool) Bool)
            (assert (A 7))
            (assert (forall ((b Bool)) (=> (A 7) (B b))))
            (assert (forall ((i Int)) (=> (B false) (A i))))
            (assert (=> (B true) false))""")
        self.assertTrue(edge(p.loop, (0, 7), (1, 1)))
        self.assertFalse(edge(p.loop, (0, 7), (1, 7)))
        self.assertTrue(edge(p.loop, (1, 0), (0, -40)))
        self.assertFalse(edge(p.loop, (1, 2), (0, -40)))
        p.check_trace(solve(p.loop, BMC, max_depth=1)["trace"])

    def test_locations_with_identical_signatures_stay_disjoint(self):
        p = parse_chc("""
            (declare-fun B (Int) Bool)
            (declare-fun A (Int) Bool)
            (assert (A 0))
            (assert (=> (B 0) (A 0)))
            (assert (=> (B 0) false))""")
        self.assertEqual([x["relation"] for x in p.layout.describe()], ["A", "B"])
        p.check_invariant("pc == 0")
        self.assertFalse(edge(p.loop, (0, 0), (0, 0)))
        self.assertEqual(solve(p.loop, BMC, max_depth=2)["status"], "UNKNOWN")

    def test_pc_only_with_error_sink(self):
        p = parse_chc("""
            (declare-fun entry () Bool)
            (declare-fun fail () Bool)
            (assert entry)
            (assert (=> entry fail))
            (assert (not fail))""")
        self.assertEqual(p.loop.names, ("pc",))
        self.assertEqual(p.sinks, ("fail",))
        trace = solve(p.loop, BMC, max_depth=0)["trace"]
        self.assertEqual(trace["states"], [[0]])
        p.check_trace(trace)

    def test_direct_error_fact_is_an_entry(self):
        p = parse_chc("""
            (declare-fun A (Int) Bool)
            (declare-fun fail () Bool)
            (assert (A 0))
            (assert (forall ((n Int)) (=> (> n 3) fail)))
            (assert (=> (A 1) fail))
            (assert (not fail))""")
        self.assertEqual(p.sinks, ())
        trace = solve(p.loop, BMC, max_depth=0)["trace"]
        self.assertEqual(trace["states"], [[1, 0]])
        p.check_trace(trace)
        with self.assertRaisesRegex(ValueError, "init"):
            p.check_invariant("pc == 0")

    def test_nullary_dispatch_with_multiple_queries_and_local_witness(self):
        p = parse_chc("""
            (declare-fun start () Bool)
            (declare-fun work (Int) Bool)
            (declare-fun done () Bool)
            (assert start)
            (assert (forall ((x Int) (inc Int))
                (=> (and start (= inc 2) (= x (+ inc 1))) (work x))))
            (assert (=> (work 3) done))
            (assert (=> (work 5) false))
            (assert (=> (and done true) start))
            (assert (not done))""")
        self.assertEqual(len(p.layout.relations), 3)
        trace = solve(p.loop, BMC, max_depth=2)["trace"]
        self.assertEqual(trace["states"], [[0, 0], [1, 3], [2, 0]])
        p.check_trace(trace)

    def test_equivalence_rejects_corrupt_control_flow(self):
        p = load_chc(EXAMPLES / "multi_phase_safe.smt2")
        pc = p.loop.next_state[0]
        first, second = p.loop.transition.children()
        mutated = z3.Or(z3.substitute(first, (pc, z3.IntVal(1))), second)
        with self.assertRaisesRegex(ValueError, "step"):
            check_equivalence(replace(p.loop, transition=mutated), p.rules, Budget(5000))
        # Even a bug in the shared compiler/certificate layout is caught by
        # the independent reference image, which binds native arguments.
        from loopinv.chc import Layout

        vector = Layout.vector

        def swapped(layout, atom):
            tag, *args = vector(layout, atom)
            return (1 - tag, *args)

        with patch.object(Layout, "vector", swapped), self.assertRaisesRegex(ValueError, "init"):
            load_chc(EXAMPLES / "multi_phase_safe.smt2")

    def test_cli_and_single_relation_compatibility(self):
        result = cli(EXAMPLES / "multi_phase_unsafe.smt2", "--method", "bmc", "--max-depth", 2)
        self.assertEqual(result["chc_status"], "unsat")
        self.assertEqual(result["chc"]["locations"][1]["sorts"], ["Int", "Bool"])
        self.assertEqual(result["chc"]["arguments"][0], "pc")
        single = load_chc(SAFE)
        self.assertEqual(single.loop.names, ("x0",))
        self.assertNotIn("locations", single.describe())


class ExistentialStepTests(unittest.TestCase):
    @staticmethod
    def source(variables=65):
        binders = " ".join(f"(k{i} Int)" for i in range(variables))
        # Distinct choices per step, plus local equalities that do not add
        # state dimensions. The initial point is the only entry.
        copies = " ".join(f"(= k{i} k0)" for i in range(1, variables))
        return f"""
            (declare-fun A (Bool Int) Bool)
            (declare-fun B (Int) Bool)
            (assert (A false 0))
            (assert (forall ((b Bool) (x Int) (y Int) {binders})
               (=> (and (A b x) {copies} (<= 1 k0) (<= k0 2) (= y (+ x k0)))
                   (A (not b) y))))
            (assert (=> (A false 3) (B 3)))
            (assert (=> (B 3) false))"""

    def test_fresh_witnesses_and_native_replay(self):
        p = parse_chc(self.source())
        self.assertEqual(p.describe()["existential_steps"], 1)
        self.assertEqual(p.loop.names, ("pc", "x0", "x1"))
        self.assertEqual(solve(p.loop, BMC, max_depth=2)["status"], "UNKNOWN")
        trace = solve(p.loop, BMC, max_depth=3)["trace"]
        self.assertEqual(trace["branches"], [1, 1, 2])
        self.assertEqual(trace["states"][2:], [[0, 0, 3], [1, 3, 0]])
        parse_chc(self.source()).check_trace(trace)
        trace["states"][1][-1] = 5
        with self.assertRaisesRegex(ValueError, "invalid branch"):
            p.check_trace(trace)

    def test_closed_witness_search_respects_budget(self):
        from loopinv.trace import _holds

        k = z3.Int("k")
        goal = z3.Exists(k, z3.And(k >= 1, k <= 2))
        self.assertTrue(_holds(goal, (), ()))
        self.assertFalse(_holds(z3.Exists(k, z3.And(k >= 1, k < 0)), (), ()))
        with self.assertRaises(SearchStopped):
            _holds(goal, (), (), Budget(0))

    def test_equivalence_rejects_wrong_witness_block(self):
        p = parse_chc(self.source())
        step, goto = p.loop.transition.children()
        guard, _ = step.children()
        for wrong in (z3.BoolVal(True), z3.Exists(z3.Int("k"), z3.BoolVal(True)),
                      z3.Exists(p.rules[1].variables, z3.BoolVal(False))):
            altered = z3.Or(z3.And(guard, wrong), goto)
            with self.assertRaisesRegex(ValueError, "step"):
                check_equivalence(replace(p.loop, transition=altered), p.rules, Budget(5000))

    def test_projection_and_scoped_steps_agree(self):
        eager = parse_chc(self.source(64))
        deferred = parse_chc(self.source(65))
        self.assertEqual(eager.describe()["existential_steps"], 0)
        solver = z3.Solver()
        solver.add(z3.Xor(eager.loop.transition, deferred.loop.transition))
        self.assertEqual(Budget(5000).check(solver, "verification"), z3.unsat)


class FrontendTests(unittest.TestCase):
    def test_metadata_is_ignored_and_quoted_names_work(self):
        label = '\ufeff; ignored\n(set-info :source "comment ; ()")\n(set-info :status unsat)\n'
        original = SAFE.read_text()
        p = parse_chc(label + original.replace("Reach", "|two words|"))
        self.assertEqual(p.relation, "two words")
        self.assertEqual(solve(p.loop)["status"], "PROVED")

    def test_digest_binds_input_and_is_independent_of_projection_order(self):
        p = load_chc(UNSAFE)
        trace = solve(p.loop, BMC, max_depth=2)["trace"]
        branch, = p.loop.transition.children()
        reordered = replace(p.loop, transition=z3.Or(z3.And(*reversed(branch.children()))))
        self.assertEqual(program_digest(reordered), trace["program_sha256"])
        replace(p, loop=reordered).check_trace(trace)
        changed = parse_chc(UNSAFE.read_text().replace("inc 2", "inc 3"))
        with self.assertRaisesRegex(ValueError, "header"):
            changed.check_trace(trace)

    def test_unsupported_features_fail_closed(self):
        cases = [
            "(declare-fun B (Real) Bool) (assert (B 1.5))",
            "(declare-fun Q (Int) Bool) (assert (=> (and (P 0) (Q 1)) false))",
            "(assert (=> (and (P 0) (P 1)) (P 2)))",
            "(assert (forall ((x Int)) (=> (P x) (P (* x x)))))",
            "(assert (forall ((x Int)) (=> (P x) (P (mod 2 x)))))",
            "(assert (P (div 1 0)))",
            "(assert (=> (or (P 0) (P 1)) false))",
            "(assert (=> (exists ((x Int)) (P x)) false))",
            "(assert (=> true false))",
            "(check-sat) (assert (P 0))",
            '(include "ignored.smt2")',
            "(set-option :timeout 1)",
        ]
        for case in cases:
            with self.subTest(case=case), self.assertRaises(UnsupportedCHC):
                parse_chc(DECL + BAD + case)
        with self.assertRaises(UnsupportedCHC):
            parse_chc(DECL + "(assert (P 0))")
        for bad in ("(", ")", "(assert (P true))", "outside"):
            with self.assertRaises(ValueError):
                parse_chc(DECL + bad + BAD)

    def test_constraint_heads_and_negated_sink(self):
        direct = parse_chc(DECL + """
            (assert (P 0))
            (assert (forall ((x Int)) (=> (P x) (>= x 0))))""")
        direct.check_invariant("x0 >= 0")
        negated = parse_chc(UNSAFE.read_text().replace("(=> fail false)", "(not fail)"))
        self.assertEqual(negated.sinks, ("fail",))
        negated.check_trace(solve(negated.loop, BMC, max_depth=2)["trace"])

    def test_dev_driver_uses_only_supplied_inputs(self):
        from evaluation.chc_import import inspect_dev

        data = [("a", SAFE.read_bytes()), ("b", UNSAFE.read_bytes()),
                ("c", b"(declare-fun Q (Real) Bool) (assert (Q 1.5))"),
                ("d", (EXAMPLES / "mixed_flag_safe.smt2").read_bytes()),
                ("e", (EXAMPLES / "multi_phase_unsafe.smt2").read_bytes())]
        with patch("evaluation.chc_import.load_dev", return_value=data):
            rows = list(inspect_dev(probe=True))
        self.assertEqual([r["status"] for r in rows],
                         ["IMPORTED", "IMPORTED", "UNSUPPORTED", "IMPORTED", "IMPORTED"])
        self.assertEqual((rows[4]["pc"], rows[4]["relations"], rows[4]["bool_slots"]), (1, 2, 1))
        self.assertEqual(rows[4]["bmc"], "VIOLATED")
        self.assertEqual((rows[3]["bool_slots"], rows[3]["int_slots"]), (1, 1))
        self.assertEqual(rows[0]["ice_portfolio"], "PROVED")
        self.assertEqual(rows[1]["bmc"], "VIOLATED")
        self.assertNotIn("bmc", rows[2])

    def test_cli_shared_budget_and_unsupported_status(self):
        with patch("loopinv.chc.check_equivalence", side_effect=SearchStopped("timeout")):
            result = cli(SAFE)
            self.assertEqual((result["status"], result["chc_status"]), ("UNKNOWN", "unknown"))
        with TemporaryDirectory() as temp:
            path = Path(temp) / "bad.chc"
            path.write_text("(declare-fun Q (Real) Bool) (assert (Q 1.5))")
            result = cli(path)
            self.assertEqual((result["status"], result["chc_status"]), ("UNSUPPORTED", "unknown"))

    def test_cli_proof_and_replay(self):
        result = cli(SAFE, "--method", "quadratic")
        self.assertEqual((result["status"], result["chc_status"]), ("PROVED", "sat"))
        self.assertEqual(result["chc"]["checked_rules"], 3)
        self.assertGreaterEqual(result["total_ms"], result["chc"]["import_ms"])
        with TemporaryDirectory() as temp:
            path = Path(temp) / "trace.json"
            result = cli(UNSAFE, "--method", "bmc", "--max-depth", 2, "--trace-out", path)
            self.assertEqual((result["status"], result["chc_status"]), ("VIOLATED", "unsat"))
            self.assertEqual(cli(UNSAFE, "--check-trace", path)["depth"], 2)
        self.assertNotIn("chc", cli(EXAMPLES / "sheared_counter.json"))


if __name__ == "__main__":
    unittest.main()
