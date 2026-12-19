"""Check guessed endpoints, unrestricted resumption and the concrete replay gate."""
from dataclasses import replace
from time import monotonic
from unittest import TestCase
from unittest.mock import patch

from loopinv import deep_probe as deep, verify
from loopinv.bmc import Unrolling
from loopinv.chc import parse_chc
from loopinv.guided import guided_bmc
from loopinv.ice import Budget, SearchStopped
from loopinv.scheduling import isolated_loop
from tests.test_scheduling import counter

TAGGED = """
(declare-fun R (Int) Bool)
(declare-fun S (Int) Bool)
(assert (R 0))
(assert (forall ((i Int)) (=> (R i) (R (+ i 1)))))
(assert (forall ((i Int)) (=> (and (R i) (< i 16)) (R i))))
(assert (forall ((i Int)) (=> (R i) (S i))))
(assert (forall ((i Int)) (=> (and (R i) (> i 16)) false)))
(assert (forall ((i Int)) (=> (and (S i) (< i 0)) false)))
"""

PERIODIC = """
(declare-fun R (Int Int Bool) Bool)
(assert (R 0 0 true))
(assert (forall ((i Int)(j Int)(b Bool)(c Bool))
  (=> (and (R i j b) (<= j 3))
      (R (+ i 1) (ite b (+ j 1) 0) c))))
(assert (forall ((i Int)(j Int)(b Bool)) (=> (and (R i j b) (> i 64)) false)))
"""


class DeepProbeTests(TestCase):
    def test_tagged_path_is_concrete(self):
        p = parse_chc(TAGGED)
        plans = list(deep.plans(p.loop,None))
        self.assertEqual([x[0] for x in plans],[20,24])
        stats = []
        trace = deep.probe(isolated_loop(p.loop),20,Budget(3000),stats)
        self.assertEqual(trace["depth"],20)
        p.check_trace(trace)
        self.assertFalse(list(deep.plans(p.loop,19)))
        self.assertEqual(stats[0]["result"],"verified")

    def test_pulsed_inputs(self):
        p = parse_chc(PERIODIC)
        self.assertEqual(list(deep.plans(p.loop,65)),[(65,4,(2,),2)])
        self.assertFalse(list(deep.plans(p.loop,64)))
        trace = deep.probe(p.loop,None,Budget(4000),[])
        p.check_trace(trace)
        self.assertEqual(trace["depth"],65)
        self.assertEqual([s[-1] for s in trace["states"][:8]],[1,1,1,0]*2)

    def test_end_to_end_and_bound(self):
        p = parse_chc(PERIODIC)
        result = verify.solve(p.loop,verify.DEEP,timeout_ms=4000)
        self.assertEqual(result["status"],"VIOLATED")
        p.check_trace(result["trace"])
        r = verify.solve(p.loop,verify.DEEP,max_depth=2,timeout_ms=650)
        self.assertEqual(r["status"],"UNKNOWN")
        self.assertIsNone(r["trace"])

    def test_no_decision_from_failed_guesses(self):
        p = parse_chc(TAGGED.replace("(> i 16)","(< i 0)"))
        stats = []
        self.assertIsNone(deep.probe(p.loop,None,Budget(3000),stats))
        self.assertEqual([x["result"] for x in stats],["restricted unsat"]*2)
        self.assertFalse(list(deep.plans(replace(p.loop,constants=(999999,)),None)))
        self.assertFalse(list(deep.plans(counter(20),None)))

    def test_invalid_model_and_timeout_are_inconclusive(self):
        p = parse_chc(TAGGED)
        for e in (ValueError("invalid candidate"),SearchStopped("deadline")):
            with patch.object(deep,"exact",side_effect=e):
                self.assertIsNone(deep.probe(p.loop,None,Budget(1000),[]))
        with patch.object(deep,"exact",return_value=[(0,0)]):
            self.assertIsNone(deep.probe(p.loop,None,Budget(1000),[]))
        with self.assertRaises(SearchStopped):
            deep.exact(p.loop,next(deep.plans(p.loop,None)),Budget(1000),monotonic()-1)

    def test_no_prefix_repetition_or_skipped_dead_end(self):
        loop = counter(6)
        prefix = Unrolling(isolated_loop(loop))
        self.assertIsNone(prefix.search(4,Budget(1000)))
        result = guided_bmc(loop,(),"plain",max_depth=10,prefix_search=prefix)
        self.assertEqual(result["depth"],6)
        self.assertEqual(result["plain_queries"],2)
        self.assertEqual(result["resumed_unsat"],4)

    def test_interrupted_frame_is_retried(self):
        prefix = Unrolling(counter(3))
        prefix.search(2,Budget(1000))
        with patch.object(prefix,"probe",side_effect=SearchStopped("slice")):
            with self.assertRaises(SearchStopped):
                prefix.search(6,Budget(1000))
        self.assertEqual(prefix.last_unsat,2)
        self.assertEqual(len(prefix.states),4)
        self.assertEqual(prefix.search(3,Budget(1000)),[(i,) for i in range(4)])
        self.assertEqual(len(prefix.states),4)

    def test_foreign_prefix_rejected(self):
        result = guided_bmc(counter(9),(),"plain",prefix_search=Unrolling(counter(6)))
        self.assertEqual(result["status"],"UNKNOWN")
        self.assertIn("different program",result["reason"])
