from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

from loopinv import batch_partition as batch,zone_refinement as zone
from loopinv.chc import parse_chc
from loopinv.ice import Budget
from tests.test_chc_paths import SAFE,EXAMPLES,collect,P,Q,X


class BatchPartitionTests(TestCase):
    def setUp(self):
        self.p = parse_chc(SAFE)
        self.b = Budget(4000)

    def test_cut_splits_support(self):
        bank = zone.Partitioned(self.p.loop,(0,1),{})
        c = batch.choose(bank,{P,Q},X,self.b)
        self.assertNotEqual(c.holds(P),c.holds(Q))
        self.assertFalse(c.holds(X))
        self.assertIsNone(batch.choose(bank,{P,Q,X},X,self.b))

    def test_per_base_limit_and_reverse_order(self):
        path = [SimpleNamespace(version=SimpleNamespace(key=(i%2,i//2))) for i in range(4)]
        h = SimpleNamespace(bank=SimpleNamespace(bits=(0,)),supports=lambda *a,**k:{P})
        for link in path:
            link.demand = X
        with patch.object(batch,"choose",return_value=True):
            self.assertEqual(batch.proposals(h,path,self.b),[((1,),True),((0,),True)])
            self.assertEqual(batch.proposals(h,path,self.b,cap=1),[((1,),True)])

    def test_proof_and_real_path(self):
        for unsafe in (False,True):
            p = parse_chc(SAFE+"(assert (=> (R false false 0) (R true false 7)))") if unsafe else self.p
            stats = {}
            proof = zone.attempt(p.loop,collect(p,EXAMPLES),self.b,stats,"batch")
            if unsafe:
                self.assertIsNone(proof)
                self.assertEqual(stats["halt"],"feasible path")
            else:
                self.assertGreater(stats["batch_added"],0)
                p.check_invariant(proof[1])
