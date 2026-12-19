"""Compare every fit and the forced closure with a fresh single-relation search."""
from random import Random
from types import SimpleNamespace
from unittest import TestCase

from loopinv import disjunctions as d
from loopinv.chc import load_chc
from loopinv.guarded import GuardedSearch
from loopinv.ice import Budget,SearchStopped
from loopinv.incremental_pairs import IncrementalPairs
from tests.test_disjunctions import FLAGS,REGIONS


class IncrementalPairTests(TestCase):
    def test_all_prefixes(self):
        rng = Random(1701)
        for filename in (FLAGS,REGIONS):
            loop = load_chc(filename).loop
            for arithmetic in (False,True):
                for _ in range(18):
                    budget = Budget(15000)
                    bank = GuardedSearch(loop,(),budget)
                    live = IncrementalPairs(bank,arithmetic,budget)
                    live.row_limit = 4

                    def point():
                        return bank.reject(tuple(rng.randrange(2) if i in loop.bool_slots else rng.randrange(-4,5)
                                                 for i in range(len(loop.state))))

                    for _ in range(22):
                        k = rng.randrange(6)
                        if k==0:
                            bank.positives.append(point())
                        elif k==1:
                            bank.negatives.append(point())
                        else:
                            bank.edges.append((point(),point()))
                        ref = d.Separators(bank,arithmetic,budget)
                        a,b = ({},{}) if arithmetic else (None,None)
                        self.assertEqual(live.select(repair_stats=a),ref.select(repair_stats=b))
                        self.assertEqual(a,b)
                        self.assertEqual(set(live.required),set(ref.required))
                        for _ in range(2):
                            mask = point()
                            self.assertEqual(live.options(mask),ref.options(mask))

    def test_closure_must_revisit_an_old_edge(self):
        bank = SimpleNamespace(positives=[],negatives=[4],edges=[(2,4),(1,2)],prefix=0,
                               constants=[0],block=3,levels=(3,))
        engine = IncrementalPairs(bank,True,Budget(1000))
        self.assertIsNotNone(engine.select(repair_stats={}))
        bank.positives.append(1)
        self.assertIsNone(engine.select(repair_stats={}))
        self.assertIn(4,engine.seen)

    def test_single_axis_threshold_monotonicity(self):
        bank = SimpleNamespace(positives=[3|16,15],negatives=[],edges=[],prefix=0,
                               constants=[0,1,2,3],block=8,levels=(8,))
        engine = IncrementalPairs(bank,True,Budget(2000))
        fresh = d.Separators(bank,True,Budget(2000))
        for i in range(5):
            for j in range(5):
                target = (1<<i)-1 | ((1<<j)-1)<<4
                self.assertEqual(engine.options(target),fresh.options(target))

    def test_deadline(self):
        loop = load_chc(FLAGS).loop
        engine = IncrementalPairs(GuardedSearch(loop,(),Budget(1000)),True,Budget(0))
        with self.assertRaises(SearchStopped):
            engine.select(repair_stats={})

    def test_checked_pair_solutions(self):
        for path in (FLAGS,REGIONS):
            p = load_chc(path)
            first = SimpleNamespace(history=(),guard_basis=((),()))
            result,stats,_ = d.attempt(p.loop,first,True,Budget(3000),compact=True,reuse_pairs=True)
            self.assertIsNotNone(result)
            p.check_invariant(result[1])
            self.assertIn("closure_scans",stats)
