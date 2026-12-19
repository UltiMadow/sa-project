"""Regression tests for sparse Boolean contexts and wall-clock loans."""

from itertools import product
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

import z3

from loopinv import contexts, locations, verify
from loopinv.chc import parse_chc
from loopinv.ice import Budget, Counterexample, SearchStopped
from loopinv.progress import Refinement

PARITY = """
(declare-fun R (Bool Bool Int) Bool)
(assert (R true true 1))
(assert (R true false 0))
(assert (forall ((a Bool) (b Bool) (x Int))
  (=> (R a b x) (R (not a) (not b) x))))
(assert (forall ((a Bool) (b Bool) (x Int))
  (=> (and (R a b x) (= a b) (< x 1)) false)))
(assert (forall ((a Bool) (b Bool) (x Int))
  (=> (and (R a b x) (not (= a b)) (> x 0)) false)))"""


class RegionTests(TestCase):
    def setUp(self):
        self.program = parse_chc(PARITY)
        self.loop = self.program.loop
        self.budget = Budget(3000)

    def test_exact_guard_with_different_numeric_bounds(self):
        stats = {}
        reason,text = contexts.refine(self.loop, (), self.budget, stats)
        self.assertEqual(reason, contexts.REASON)
        self.assertEqual(stats["regions"],4)
        self.program.check_invariant(text)
        with self.assertRaises(ValueError):
            self.program.check_invariant("True")

    def test_pending_edges_fire_only_when_the_source_is_accepted(self):
        bank = contexts.Regions(self.loop, ())
        p, q, r, other = (1,1,1), (0,0,1), (0,1,0), (1,0,1)
        history = [Counterexample("preservation",q,r), Counterexample("preservation",p,q),
                   Counterexample("preservation",other,(1,0,0)), Counterexample("initialization",p)]
        self.assertTrue(bank.seed(history, self.budget))
        self.assertTrue(bank.includes(r))
        self.assertFalse(bank.includes((1,0,0)))
        self.assertFalse(bank.seed([Counterexample("exit",r)],self.budget))

    def test_membership_matches_printable_formulas_and_joins_only_weaken(self):
        bank = contexts.Regions(self.loop, ())
        points = list(product(range(2),range(2),range(-2,3)))
        self.assertTrue(z3.is_false(bank.formulas(self.budget)[0]))
        for x in ((0,0,-1),(0,1,1),(0,0,3)):
            before = {p for p in points if bank.includes(p)}
            self.assertTrue(bank.admit(x))
            self.assertTrue(bank.includes(x))
            self.assertFalse(bank.admit(x))
            forms = bank.formulas(self.budget)
            self.assertTrue(all(bank.includes(p) for p in before))
            for p in points:
                for frame, formula in zip(bank.frames, forms):
                    value = z3.simplify(z3.substitute(formula, *zip(frame,map(z3.IntVal,p))))
                    self.assertEqual(z3.is_true(value), bank.includes(p))

    def test_projection_uses_separation_and_step_changes(self):
        slots = tuple(range(12))
        zero = (0,)*len(slots)
        history = [Counterexample("initialization",zero),
                   Counterexample("exit",zero[:-1]+(1,)),
                   Counterexample("preservation",zero,zero[:-2]+(1,0))]
        chosen = contexts.choose_bits(slots,history)
        self.assertEqual(chosen[:2],(11,10))
        self.assertEqual(len(chosen),contexts.MAX_BITS)

    def test_inconsistent_sample_disables_only_the_context_attempt(self):
        history = [Counterexample(phase,(0,0,1)) for phase in ("initialization","exit")]
        stats = {}
        self.assertIsNone(contexts.attempt(self.loop,history,self.budget,stats))
        self.assertEqual(stats["stop"],"negative included")
        self.assertEqual(len(history),2)

    def test_limits_and_proof_rejection(self):
        bank = contexts.Regions(self.loop, ())
        with patch.object(contexts,"MAX_REGIONS",1):
            bank.admit((0,0,0))
            with self.assertRaises(SearchStopped):
                bank.admit((1,0,0))
        self.budget.deadline = 0
        self.assertIsNone(contexts.attempt(self.loop,(),self.budget,{}))
        self.assertIsNone(contexts.attempt(self.loop,(),self.budget,{},adaptive=True))

    def test_unsafe_mutation_and_replayed_trace(self):
        unsafe = parse_chc(PARITY.replace("(R true true 1)","(R true true 0)"))
        self.assertIsNone(contexts.attempt(unsafe.loop,(),self.budget,{}))
        for method in verify.CONTEXT_PROFILES:
            answer = verify.solve(unsafe.loop,method,timeout_ms=3000)
            self.assertEqual(answer["status"],"VIOLATED")
            unsafe.check_trace(answer["trace"])


class ProgressTests(TestCase):
    def simulate(self, inputs, deadline=1., ceiling=1.35):
        budget = SimpleNamespace(deadline=deadline)
        stats = {}
        with patch("loopinv.progress.monotonic",return_value=0.) as clock:
            control = Refinement(budget,ceiling,stats)
            for i,x in enumerate(inputs,1):
                clock.return_value = i/10
                allowed = control.record(x,i,8)
        return allowed,budget.deadline,stats

    def test_new_witnesses_grant_only_remaining_slice(self):
        allowed, end, stats = self.simulate(range(8))
        self.assertTrue(allowed)
        self.assertEqual(end,1.35)
        self.assertEqual(stats["grant_ms"],350.)
        self.assertEqual(stats["extra_rounds"],1)

    def test_repeats_expiration_or_no_slack(self):
        for inputs, end, ceiling in (([1]*8,1.,1.35),(range(8),.8,2.),(range(8),1.,.9)):
            allowed, actual, stats = self.simulate(inputs,end,ceiling)
            self.assertFalse(allowed)
            self.assertEqual(end,actual)
            self.assertNotIn("grant_ms",stats)

    def test_cumulative_loan_has_hard_cap(self):
        _, end, stats = self.simulate(range(27),ceiling=10.)
        self.assertAlmostEqual(end,2.8)
        self.assertAlmostEqual(stats["grant_ms"],1800.)

    def test_location_refinement_can_exceed_original_round_limit(self):
        mask = SimpleNamespace(graph=None, teacher=None, select=lambda budget: {}, refine=lambda *args: None)
        stats = dict(mask_rounds=0,mask_samples=0)
        budget = Budget(3000)
        control = Refinement(budget,budget.deadline,stats)
        with patch.object(locations, "violation", side_effect=[(i,i+1) for i in range(194)]+[None]):
            result = locations.LocationMasks.learn(mask,budget,stats,elastic=True,progress=control)
        self.assertEqual(result,{})
        self.assertEqual(stats["mask_rounds"],195)
