"""Equivalence, invalidation, and profile checks for region atoms."""

from itertools import product
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

import z3

from loopinv import contexts, verify
from loopinv.chc import parse_chc
from loopinv.ice import Budget


def example():
    return parse_chc("""
    (declare-fun R (Bool Bool Int) Bool)
    (assert (R true true 1))
    (assert (R true false 0))
    (assert (forall ((a Bool) (b Bool) (x Int))
      (=> (R a b x) (R (not a) (not b) x))))
    (assert (forall ((a Bool) (b Bool) (x Int))
      (=> (and (R a b x) (= a b) (< x 1)) false)))
    (assert (forall ((a Bool) (b Bool) (x Int))
      (=> (and (R a b x) (not (= a b)) (> x 0)) false)))""")


class RegionCacheTests(TestCase):
    def setUp(self):
        self.loop = SimpleNamespace(state=z3.Ints("a b x y"),next_state=z3.Ints("c d u v"),
                                    bool_slots=(0,1),constants={-3,2,0})
        self.budget = Budget(5000)

    def test_identical_formulas_through_joins_in_both_frames(self):
        old,new = (contexts.Regions(self.loop,(),cache_atoms=m) for m in (False,True))
        points = [(0,0,0,0),(0,1,0,0),(1,0,-1,1),(0,0,1,-1),
                  (0,0,-8,10),(1,0,9,9),(0,0,8,-10),(0,1,0,0)]
        for point in points:
            self.assertEqual(old.admit(point),new.admit(point))
            for a,b in zip(old.formulas(self.budget),new.formulas(self.budget),strict=True):
                self.assertTrue(a.eq(b))
        self.assertTrue(all(k==len(new.cuts) for k in new.levels[0,0]))
        for key in product((0,1),repeat=2):
            point = (*key,50,-50)
            for state,formula in zip(new.frames,new.formulas(self.budget),strict=True):
                value = z3.simplify(z3.substitute(formula,*zip(state,map(z3.IntVal,point))))
                self.assertEqual(z3.is_true(value),new.includes(point))

    def test_reuses_atoms_without_sharing_frames_or_searches(self):
        bank = contexts.Regions(self.loop,(),cache_atoms=True)
        bank.admit((0,0,0,0))
        bank.formulas(self.budget)
        guards,limits = bank.atoms[0]
        guard = guards[0,0]
        k = bank.cuts.index(0)
        bound = limits[0][k]
        self.assertEqual(len(guards),2)
        self.assertIsNone(limits[0][k+1])
        bank.admit((0,1,0,0))
        bank.formulas(self.budget)
        self.assertIs(guard,guards[0,0])
        self.assertIs(bound,limits[0][k])
        self.assertFalse(bound.eq(bank.atoms[1][1][0][k]))
        self.assertEqual(len(guards),3)
        other = contexts.Regions(self.loop,(),cache_atoms=True)
        self.assertFalse(other.atoms[0][0])
        self.assertIsNone(other.atoms[0][1][0][k])
        self.assertIsNone(contexts.Regions(self.loop,()).atoms)

    def test_bool_only_and_no_observed_regions(self):
        loop = SimpleNamespace(state=z3.Ints("a b"),next_state=z3.Ints("c d"),
                               bool_slots=(0,1),constants=set())
        r = contexts.Regions(loop,(),cache_atoms=True)
        self.assertTrue(all(map(z3.is_false,r.formulas(self.budget))))
        r.admit((1,0))
        for state,f in zip(r.frames,r.formulas(self.budget)):
            self.assertTrue(f.eq(z3.Or(z3.And(state[0]==1,state[1]==0))))

    def test_both_paths_still_check_original_rules(self):
        for cache in (False,True):
            p = example()
            with patch.object(contexts,"certificate",wraps=contexts.certificate) as check:
                _,text = contexts.refine(p.loop,(),Budget(3000),{},cache_certificate=True,
                                         cache_atoms=cache)
            self.assertTrue(check.call_args.kwargs["memoize"])
            p.check_invariant(text)
            with self.assertRaises(ValueError):
                p.check_invariant("True")

    def test_only_new_profile_enables_atom_reuse(self):
        from loopinv import disjunctions
        original = verify._live_search

        def unfinished(*args):
            result,retried = original(*args)
            result.status = "UNKNOWN"
            return result,retried

        for method in (verify.CACHED,verify.CACHED_REGIONS):
            with (patch.object(verify,"_live_search",side_effect=unfinished),
                  patch.object(disjunctions,"attempt",wraps=disjunctions.attempt) as pair):
                verify.solve(example().loop,method,timeout_ms=3000)
            self.assertTrue(pair.call_args.kwargs["cache_certificate"])
            self.assertEqual(pair.call_args.kwargs["cache_atoms"],method==verify.CACHED_REGIONS)

    def test_concrete_error_still_replays(self):
        p = parse_chc("""
            (declare-fun R (Bool Bool Int) Bool)
            (assert (R false false 0))
            (assert (forall ((x Int)) (=> (R false false x) (R true true (+ x 1)))))
            (assert (=> (R true true 1) false))""")
        result = verify.solve(p.loop,verify.CACHED_REGIONS,timeout_ms=3000)
        self.assertEqual(result["status"],"VIOLATED")
        p.check_trace(result["trace"])
