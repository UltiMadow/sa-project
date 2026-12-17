"""Local ORs never span two relations. Compaction keeps every ICE obligation."""

from random import Random
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

import z3

from loopinv import disjunctions as d, locations as loc, verify
from loopinv.chc import parse_chc
from loopinv.ice import Budget, SearchStopped
from loopinv.local_or import LocalSeparators
from loopinv.masks import viable_mask

REGIONS = """
(declare-fun A (Int) Bool)
(declare-fun B (Int Int) Bool)
(assert (A (- 3)))
(assert (A 3))
(assert (forall ((x Int)) (=> (A x) (A x))))
(assert (forall ((x Int)) (=> (A x) (B x 0))))
(assert (forall ((x Int) (y Int)) (=> (B x y) (B x (+ 1 y)))))
(assert (forall ((y Int)) (=> (B 0 y) false)))
"""


class LocalTests(TestCase):
    def setUp(self):
        self.program = parse_chc(REGIONS)
        self.budget = Budget(3000)
        self.masks = loc.LocationMasks(loc.Graph(self.program.loop), self.budget)

    def test_no_cross_location_or_parallel_pairs(self):
        engine = LocalSeparators(self.masks, self.budget)
        for offset, size, extra, bank in self.masks.blocks.values():
            self.assertEqual(engine.partners(offset), 0)
            start = offset + len(extra)
            n = len(bank.constants)
            for k in range(start, offset+size):
                self.assertEqual(list(d.indices(engine.partners(k))),
                                 list(range(start+((k-start)//n+1)*n, offset+size)))
        with self.assertRaisesRegex(ValueError, "cross-location"):
            engine.invariant([(0, self.masks.blocks[1][0])])

    def test_lazy_relation_closure_matches_explicit_columns(self):
        rng = Random(97)
        # Two tiny blocks each contain a false column and two axes of width 2.
        block = SimpleNamespace(constants=[0,1])
        blocks = {i: (i*5,5,[None],block) for i in range(2)}
        pairs = [(base+i,base+j) for base in (0,5) for i in (1,2) for j in (3,4)]
        samples = [(1+2*x) << offset for offset in (0,5) for x in range(16)]

        def explicit(p):
            return p | sum(1 << (10+k) for k,(i,j) in enumerate(pairs) if (p>>i) & (p>>j) & 1)

        for _ in range(80):
            masks = SimpleNamespace(size=10, blocks=blocks, pos=rng.sample(samples,3),
                                    neg=rng.sample(samples,2),
                                    edges=[rng.sample(samples,2) for _ in range(6)])
            live = viable_mask((1 << 18)-1, list(map(explicit,masks.pos)),
                               list(map(explicit,masks.neg)),
                               [(explicit(p), explicit(q)) for p,q in masks.edges], self.budget)
            self.assertEqual(LocalSeparators(masks,self.budget).close(), live is not None)

    def test_expiration_and_cache_limits_stop_search(self):
        engine = LocalSeparators(self.masks, self.budget)
        engine.row_limit = 0
        with self.assertRaises(SearchStopped):
            engine.viable(next(d.indices(engine.numbers)))
        self.budget.deadline = 0
        with self.assertRaises(SearchStopped):
            engine.select()

    def test_hole_requires_disjunction_and_propagates(self):
        for x in (-3, 3):
            p = (0, (x, 0))
            self.masks.refine(None, p)
            self.masks.refine(p, (1, (x, 0)))
        self.masks.refine((0, (0, 0)), None)
        self.masks.refine((1, (0, 0)), None)
        self.assertIsNone(self.masks.select(self.budget))
        engine = LocalSeparators(self.masks, self.budget)
        chosen = engine.select()
        self.assertTrue(any(i >= 0 for i, _ in chosen))
        inv = engine.invariant(chosen)
        x, y = self.masks.graph.x
        for i in inv:
            for value in (-3, 0, 3):
                term = z3.substitute(inv[i], (x, z3.IntVal(value)), (y, z3.IntVal(0)))
                self.assertEqual(z3.is_true(z3.simplify(term)), value != 0)
        self.masks.refine((0, (3, 0)), (1, (0, 0)))
        self.assertIsNone(LocalSeparators(self.masks, self.budget).select())

    def test_restore_and_validate_original_rules(self):
        with patch.object(loc.Graph, "backward", return_value=None):
            result, stats = loc.attempt(self.program.loop, True, self.budget, stable=True, local_or=True)
        self.assertEqual(result[0], loc.LOCAL_OR)
        self.assertGreater(stats["local_pairs"], 0)
        self.program.check_invariant(result[1])

    def test_ordinary_solution_never_expands(self):
        stats = dict(mask_samples=0, mask_rounds=0)
        with patch.object(loc, "violation", return_value=None):
            self.masks.learn(self.budget, stats, local_or=True)
        self.assertNotIn("local_rounds", stats)

    def test_invalid_safety_property_still_produces_trace(self):
        unsafe = parse_chc(REGIONS.replace("(B 0 y)", "(B 3 y)"))
        for method in verify.LOCAL_PROFILES:
            answer = verify.solve(unsafe.loop, method, timeout_ms=3000)
            self.assertEqual(answer["status"], "VIOLATED")
            unsafe.check_trace(answer["trace"])


def bank(neg, edges=(), pos=(), width=32):
    return SimpleNamespace(negatives=list(neg), positives=list(pos), edges=list(edges),
                           levels=[width], prefix=0, block=0)


class CompactTests(TestCase):
    def test_only_overflow_changes_selection(self):
        examples = bank([1 << i for i in range(25)])
        self.assertIsNone(d.Separators(examples, True, Budget(500)).select())
        stats = {}
        result = d.Separators(examples, True, Budget(500)).select(repair_stats=stats)
        self.assertEqual(len(result), 25)
        self.assertEqual(stats["compact_rounds"], 1)
        examples.negatives.pop()
        stats = {}
        self.assertEqual(len(d.Separators(examples, True, Budget(500)).select(repair_stats=stats)), 24)
        self.assertFalse(stats)

    def test_rejecting_successor_requires_predecessor(self):
        b = bank([2], [(1, 2)], [4])
        self.assertEqual(d.compact_selection(b, [(-1,0), (-1,1), (0,2)], Budget(500)),
                         [(-1,0), (-1,1)])
        with self.assertRaises(ValueError):
            d.compact_selection(b, [(-1,1)], Budget(500))

    def test_removes_redundant_disjunction_preserving_positive_examples(self):
        # Both singleton 0 and (1 or 2) reject the first negative. The
        # second negative requires the singleton. Neither rejects the positive.
        b = bank([7, 1], pos=[2])
        selected = d.compact_selection(b, [(-1,0), (1,2)], Budget(500))
        self.assertEqual(selected, [(-1,0)])

    def test_dependent_group_can_be_removed_together(self):
        b = bank([1], [(2,4), (4,2)])
        with patch.object(d, "MAX_CLAUSES", 2):
            selected = d.compact_selection(b, [(-1,0), (-1,1), (-1,2)], Budget(500))
        self.assertEqual(selected, [(-1,0)])

    def test_conflict_deadline_and_repair_bound(self):
        conflict = bank([1], pos=[1])
        self.assertIsNone(d.Separators(conflict, True, Budget(500)).select(repair_stats={}))
        b = bank([1 << i for i in range(97)], width=97)
        self.assertIsNone(d.Separators(b, True, Budget(500)).select(repair_stats={}))
        budget = Budget(1)
        budget.deadline = 0
        with self.assertRaises(SearchStopped):
            d.compact_selection(b, [(-1,0)], budget)
