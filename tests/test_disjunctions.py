"""Check lazy disjunction search against explicit columns and original rules."""

from itertools import product
from pathlib import Path
from random import Random
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

from loopinv import disjunctions as d, verify
from loopinv.chc import load_chc, parse_chc
from loopinv.guarded import GuardedSearch
from loopinv.ice import Budget, Counterexample, SearchStopped
from loopinv.masks import viable_mask

ROOT = Path(__file__).resolve().parents[1]/"examples"
FLAGS = ROOT/"pair_flags.smt2"
REGIONS = ROOT/"pair_regions.smt2"


def attempt(program, arithmetic=True, history=()):
    first = SimpleNamespace(history=history, guard_basis=((), ()))
    answer, stats, fresh = d.attempt(program.loop, first, arithmetic, Budget(3000))
    if answer:
        program.check_invariant(answer[1])
    return answer, stats, fresh


class SeparatorTests(TestCase):
    def test_pair_semantics(self):
        loop = load_chc(FLAGS).loop
        bank = GuardedSearch(loop, (), Budget(1000))
        engine = d.Separators(bank, True, Budget(3000))
        for point in product((0, 1), (0, 1), (-1, 0, 1)):
            mask = bank.reject(point)
            for left in range(bank.prefix + bank.block):
                for right in d.indices(engine.partners(left)):
                    self.assertGreater(right, left)
                    item = engine.decode((left, right))
                    self.assertEqual(not item.holds(point), bool(mask>>left & mask>>right & 1))

    def test_lazy_fixpoint_matches_full_cartesian_closure(self):
        rng = Random(96)
        loop = load_chc(FLAGS).loop
        points = list(product((0,1), (0,1), (-1,0,1)))
        for extended in (False, True):
            budget = Budget(5000)
            bank = GuardedSearch(loop, (), budget)
            n = bank.prefix + bank.block
            pairs = [(i,j) for i in range(bank.prefix) for j in range(bank.levels[-1])
                     if ((j < bank.prefix and i//2 < j//2)
                         or (j >= n and i//2 < (j-n)//(2*bank.block)))]
            if extended:
                pairs += [(i,j) for i in range(bank.prefix,n) for j in range(i+1,n)]
            width = bank.levels[-1]
            augmented = {}
            for p in points:
                mask = bank.reject(p)
                extra = sum(1<<k for k,(i,j) in enumerate(pairs) if mask>>i & mask>>j & 1)
                augmented[mask] = mask | extra<<width
            keys = sorted(augmented)
            for _ in range(60):
                bank.positives = rng.sample(keys,3)
                bank.negatives = rng.sample(keys,2)
                bank.edges = [tuple(rng.sample(keys,2)) for _ in range(5)]
                engine = d.Separators(bank, extended, budget)
                viable = viable_mask((1<<(width+len(pairs)))-1,
                                    [augmented[p] for p in bank.positives],
                                    [augmented[p] for p in bank.negatives],
                                    [(augmented[p],augmented[q]) for p,q in bank.edges],budget)
                self.assertEqual(engine.close(), viable is not None)
                chosen = engine.select()
                if chosen is not None:
                    def accepts(p):
                        return not any((i < 0 or p>>i & 1) and p>>j & 1 for i,j in chosen)
                    self.assertTrue(all(accepts(p) for p in bank.positives))
                    self.assertFalse(any(accepts(p) for p in bank.negatives))
                    self.assertTrue(all(not accepts(p) or accepts(q) for p,q in bank.edges))

    def test_no_pairs_needed(self):
        bank = GuardedSearch(load_chc(FLAGS).loop, (), Budget(1000))
        bank.observe([Counterexample("exit",(1,0,2))],Budget(1000))
        engine = d.Separators(bank, True, Budget(1000))
        self.assertIsNotNone(engine.select())
        self.assertEqual(set(engine.rows),{-1})

    def test_conflicting_implications(self):
        bank = GuardedSearch(load_chc(FLAGS).loop, (), Budget(1000))
        a,b,c = (0,0,0),(1,0,1),(0,1,1)
        bank.observe([Counterexample("initialization",a),Counterexample("exit",c),
                      Counterexample("preservation",b,c),Counterexample("preservation",a,b)],Budget(1000))
        self.assertIsNone(d.Separators(bank,True,Budget(2000)).select())

    def test_expired_budget(self):
        bank = GuardedSearch(load_chc(REGIONS).loop, (), Budget(1000))
        wall = Budget(1)
        wall.deadline = 0
        with self.assertRaises(SearchStopped):
            d.Separators(bank,True,wall).select()


class IntegrationTests(TestCase):
    def test_pure_boolean_pair(self):
        p = parse_chc("""
        (declare-fun A (Bool Bool) Bool)
        (assert (A true false))
        (assert (A false true))
        (assert (=> (A true true) false))""")
        answer, stats, _ = attempt(p,False)
        self.assertEqual(answer[0],d.BOOLEAN)
        self.assertEqual(stats["boolean_pairs"],1)

    def test_double_guard(self):
        p = load_chc(FLAGS)
        answer, stats, _ = attempt(p,False)
        self.assertEqual(answer[0],d.BOOLEAN)
        self.assertGreater(stats["double_guards"],0)
        self.assertIsNone(attempt(parse_chc(FLAGS.read_text().replace("true true 1","true true 0")))[0])

    def test_two_unbounded_axes(self):
        p = load_chc(REGIONS)
        self.assertIsNone(attempt(p,False)[0])
        answer, stats, _ = attempt(p)
        self.assertEqual(answer[0],d.ARITHMETIC)
        self.assertGreater(stats["arithmetic_pairs"],0)
        self.assertIsNone(attempt(parse_chc(REGIONS.read_text().replace("R 1 1","R 0 1")))[0])

    def test_two_sided_gap_and_replay(self):
        p = parse_chc("""
        (declare-fun A (Int) Bool)
        (assert (A 0))
        (assert (A 2))
        (assert (=> (A 1) false))""")
        answer, _, history = attempt(p)
        self.assertEqual(answer[0],d.ARITHMETIC)
        second, stats, extra = attempt(p,True,history)
        self.assertEqual(second[0],d.ARITHMETIC)
        self.assertEqual(stats["seed_samples"],len(history))
        self.assertEqual(extra,())

    def test_location_graph_uses_E(self):
        p = load_chc(ROOT/"location_switch.smt2")
        self.assertEqual(attempt(p),(None,{},()))

    def test_refutation_before_extension(self):
        p = parse_chc(REGIONS.read_text().replace("R 1 1","R 0 1"))
        for mode in verify.PAIR_PROFILES:
            with patch.object(d,"attempt",side_effect=AssertionError("late search")):
                r = verify.solve(p.loop,mode)
            self.assertEqual(r["status"],"VIOLATED")
            p.check_trace(r["trace"])

    def test_pipeline_preserves_history_and_validates_proof(self):
        for mode,path in zip(verify.PAIR_PROFILES,(FLAGS,REGIONS),strict=True):
            p = load_chc(path)
            result, snapshot = verify.run_guided(p.loop,mode)
            self.assertEqual(result["status"],"PROVED")
            # Location ICE uses reduced graph states, outside the original-state snapshot.
            local = result["location_stats"].get("mask_samples", 0)
            self.assertEqual(result["samples"], len(snapshot.examples)+local)
            snapshot.validate(p.loop)
            p.check_invariant(result["invariant"])
