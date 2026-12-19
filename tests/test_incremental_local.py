"""Incremental local clauses must agree with a fresh ordered E3 repair."""

from random import Random
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

from loopinv import locations,verify
from loopinv.chc import parse_chc
from loopinv.guarded import MAX_CLAUSES
from loopinv.disjunctions import REPAIR_LIMIT
from loopinv.ice import Budget,SearchStopped
from loopinv.incremental_local import IncrementalLocal
from loopinv.local_or import OrderedSeparators


def masks():
    bank = SimpleNamespace(constants=(-2,0,1,3))
    return SimpleNamespace(size=26,blocks={i:(13*i,13,[None],bank) for i in (0,1)},
                           pos=[],neg=[],edges=[],forced=set())


def point(i,x,y,z):
    return (1 | ((1<<x)-1)<<1 | ((1<<y)-1)<<5 | ((1<<z)-1)<<9) << (13*i)


class IncrementalLocalTests(TestCase):
    def setUp(self):
        self.bank = masks()
        self.budget = Budget(30000)
        self.engine = IncrementalLocal(self.bank,self.budget)

    def equivalent(self):
        bank = SimpleNamespace(**vars(self.bank))
        bank.forced = set()
        ref = OrderedSeparators(bank,self.budget)
        a,b = {},{}
        expected = ref.select(repair_stats=a)
        actual = self.engine.select(repair_stats=b)
        self.assertEqual(actual,expected)
        self.assertEqual(a,b)
        self.assertEqual(set(self.engine.required),set(ref.required))
        return actual

    def test_random_two_location_streams(self):
        rng = Random(984)
        for _ in range(120):
            self.bank = masks()
            self.engine = IncrementalLocal(self.bank,self.budget)
            def sample():
                return point(rng.randrange(2),*(rng.randrange(5) for _ in range(3)))
            for _ in range(25):
                k = rng.randrange(10)
                if k<2:
                    self.bank.pos.append(sample())
                elif k<4:
                    self.bank.neg.append(sample())
                else:
                    self.bank.edges.append((sample(),sample()))
                self.equivalent()

    def test_forced_successor_reopens_old_edges(self):
        a,b,c = point(0,3,3,1),point(1,2,1,2),point(0,1,2,4)
        self.bank.edges.extend([(b,c),(a,b),(c,a)])
        self.bank.neg.append(c)
        self.assertTrue(self.equivalent())
        self.bank.pos.append(a)
        self.assertIsNone(self.equivalent())
        self.assertIn(c,self.engine.seen)

    def test_pair_rows_and_incremental_coverage(self):
        self.bank.pos.extend([point(0,2,0,0),point(0,0,2,0)])
        self.bank.neg.append(point(0,2,2,0))
        self.assertEqual(self.equivalent(),[(1,5)])
        self.bank.edges.append((point(1,3,2,3),point(0,2,2,0)))
        self.equivalent()
        self.assertGreater(self.engine.reused,0)
        scans = self.engine.scans
        self.equivalent()
        self.assertEqual(self.engine.scans,scans)
        self.assertEqual(self.engine.visited,0)

    def test_identical_negative_and_edge_index_sets(self):
        self.bank.neg.extend([point(0,1,1,0),point(1,3,0,1)])
        self.bank.edges.extend([(point(1,2,1,2),point(0,1,1,0)),
                                (point(0,3,3,2),point(1,3,0,1))])
        self.equivalent()
        self.bank.pos.extend([point(0,0,1,0),point(1,2,0,0)])
        self.equivalent()

    def test_sparse_transpose_updates_only_appended_samples(self):
        a,b = point(0,2,2,3),point(1,2,2,3)
        self.bank.neg.extend([a,b,a])
        self.bank.edges.extend([(a,b),(b,a)])
        self.assertEqual(self.engine.rejected(1,5),(5,1,2))
        self.bank.edges.append((a,a))
        self.bank.neg.append(a)
        self.assertEqual(self.engine.rejected(1,5),(13,5,6))
        self.assertEqual(self.engine.reused,7)

    def test_cold_row_eviction_preserves_first_pair(self):
        self.bank.pos.extend([point(0,2,0,0),point(0,0,2,0)])
        self.bank.neg.append(point(0,2,2,0))
        self.engine.rows.update({k:0 for k in (9,10,11,12)})
        self.engine.row_limit = len(self.engine.rows)
        self.assertEqual(self.equivalent(),[(1,5)])
        self.assertLessEqual(len(self.engine.rows),self.engine.row_limit)

    def test_compaction_and_repair_limits(self):
        # One false column per location. Each negative needs its own blocker.
        count = REPAIR_LIMIT+1
        b = SimpleNamespace(constants=(0,))
        self.bank = SimpleNamespace(size=count,blocks={i:(i,1,[None],b) for i in range(count)},
                                    pos=[],neg=[],edges=[],forced=set())
        self.engine = IncrementalLocal(self.bank,self.budget)
        for n in (MAX_CLAUSES,MAX_CLAUSES+1,REPAIR_LIMIT,REPAIR_LIMIT+1):
            self.bank.neg.extend(1<<i for i in range(len(self.bank.neg),n))
            actual = self.equivalent()
            if n<=REPAIR_LIMIT:
                self.assertEqual(len(actual),n)
            else:
                self.assertIsNone(actual)

    def test_deadline_still_applies(self):
        self.equivalent()
        self.budget.deadline = 0
        with self.assertRaises(SearchStopped):
            self.engine.select(repair_stats={})

    def test_checked_local_proof_and_trace(self):
        program = parse_chc("""
            (declare-fun A (Int) Bool)
            (declare-fun B (Int) Bool)
            (assert (A 0))
            (assert (forall ((x Int)) (=> (A x) (B (+ x 2)))))
            (assert (forall ((x Int)) (=> (B x) (A (- x 2)))))
            (assert (=> (B 0) false))""")
        with patch.object(locations.Graph,"backward",return_value=None), \
                patch.object(locations.LocationMasks,"select",return_value=None):
            proof,stats = locations.attempt(program.loop,True,self.budget,protected=True,
                                           stable=True,local_or=True,relation_model=True,
                                           extend=True,incremental=True,incremental_local=True)
        self.assertIn("local_reused",stats)
        self.assertIsNotNone(proof)
        program.check_invariant(proof[1])
        bad = parse_chc("""
            (declare-fun R (Bool Bool Int) Bool)
            (assert (R false false 0))
            (assert (forall ((x Int)) (=> (R false false x) (R true true (+ x 1)))))
            (assert (=> (R true true 1) false))""")
        answer = verify.solve(bad.loop,verify.INCREMENTAL_LOCAL,timeout_ms=3000)
        self.assertEqual(answer["status"],"VIOLATED")
        bad.check_trace(answer["trace"])
