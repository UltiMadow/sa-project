from unittest import TestCase
from unittest.mock import patch
from types import SimpleNamespace

from loopinv import verify,deep_probe
from loopinv.elastic import ElasticRefinement
from tests.test_elastic import clock


class ProgressTests(TestCase):
    def setUp(self):
        self.now = self.enterContext(patch("loopinv.elastic.monotonic",return_value=0.))

    def test_consumes_only_on_progress(self):
        for fresh,changing in ((True,True),(True,False),(False,True)):
            plan = ElasticRefinement.location(clock(6.),clock(8.),{},True,5)
            ceiling = plan.ceiling
            plan.allow_progress(clock(8.))
            for n in range(1,193):
                self.now.return_value = .01*n
                plan.candidate(n if changing else 0)
                plan.record(n if fresh else 0,n,192)
            self.assertEqual(plan.ceiling,7.05 if changing and fresh else ceiling)

    def test_more_rounds_and_parent_reserve(self):
        plan = ElasticRefinement.context(clock(1.),clock(8.),{})
        plan.allow_progress(clock(10.),clock(8.))
        for n in range(1,641):
            self.now.return_value = n*.005
            plan.candidate(n)
            self.assertEqual(plan.record(n,n,192),n<640)
        self.assertLessEqual(plan.budget.deadline,7.55)
        self.assertEqual(plan.stats["refinement_stop"],"round cap")

    def test_budget_classification(self):
        for width,expect in ((8,1450),(9,850)):
            loop = SimpleNamespace(relation_arities=(width,1))
            with patch.object(verify,"pool_size",return_value=10**8),patch.object(verify,"synthesize") as synth:
                verify._live_search(loop,verify.PROGRESS_BUDGET,10000,SimpleNamespace(),())
                self.assertEqual(synth.call_args.kwargs["timeout_ms"],expect)

    def test_long_periodic_only(self):
        for length,period,expected in ((120,11,2.),(300,0,2.),(300,11,2.75)):
            with patch.object(deep_probe,"monotonic",return_value=0.),patch.object(
                    deep_probe,"plans",return_value=[(length,period,(),0)]),patch.object(
                    deep_probe,"exact",return_value=None) as exact:
                deep_probe.probe(None,None,clock(10.),[],long_probe=True)
                self.assertEqual(exact.call_args.args[-1],expected)
