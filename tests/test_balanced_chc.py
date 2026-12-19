"""Budget routing must preserve legacy fallback and proof/trace checks."""

from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

from loopinv import disjunctions, verify
from loopinv.chc import parse_chc
from loopinv.ice import Budget, SearchStopped
from tests.test_component_summary import CHAIN
from tests.test_chc_paths import SAFE


class BalancedTests(TestCase):
    def test_bound_and_grant_only_for_multiple_relations(self):
        for text,mode,cap,second in ((SAFE,verify.BALANCED,2000,2000),
                                     (CHAIN,verify.BALANCED,1450,400),
                                     (CHAIN,verify.COMPONENTS,2000,2000)):
            loop = parse_chc(text).loop
            policy = SimpleNamespace(early_event={"completed":True},wall=Budget(10_000),
                                     winner=None,paused=0)
            first = SimpleNamespace(status="UNKNOWN",elapsed_ms=cap,rounds=2,
                                    queries={},history=(),replay_ms=0,properties={},guard_basis=(),candidate_counts={})
            retry = SimpleNamespace(elapsed_ms=1,rounds=1,history=(),queries={},replay_ms=0,
                                    candidate_counts={})
            first.candidate_counts["fixed"] = 1
            with patch.object(verify,"synthesize",side_effect=[first,retry]) as solve, \
                    patch.object(verify,"pool_size",return_value=1):
                verify._live_search(loop,mode,10000,policy,())
            self.assertEqual([c.kwargs["timeout_ms"] for c in solve.call_args_list],[cap,second])

    def test_deferral_and_budget(self):
        p = parse_chc(SAFE)
        first = SimpleNamespace(history=[],guard_basis=((),()))
        rec = SimpleNamespace(log={"collision":True})
        for remaining,success,expected in ((3000,True,False),(3000,False,True),(650,False,False)):
            events = []

            def learn(*args,**kwargs):
                events.append("old")
                if success:
                    return ("proof","text")
                raise SearchStopped("slice exhausted")

            def restart(loop,log,child,stats,mode):
                events.append("new")
                self.assertLessEqual(child.deadline,wall.deadline)

            wall = Budget(remaining)
            with patch("loopinv.contexts.attempt",return_value=None), \
                    patch.object(disjunctions,"learn",side_effect=learn), \
                    patch("loopinv.zone_refinement.attempt",side_effect=restart):
                disjunctions.attempt(p.loop,first,True,wall,multiguard=True,
                                     deferred=True,provenance=rec)
            self.assertEqual(events,["old","new"] if expected else ["old"])

    def test_real_verdicts(self):
        p = parse_chc(CHAIN)
        r = verify.solve(p.loop,verify.BALANCED,timeout_ms=5000)
        self.assertEqual(r["status"],"PROVED")
        p.check_invariant(r["invariant"])
        q = parse_chc(CHAIN.replace("(= a 0)","(= a 1)"))
        r = verify.solve(q.loop,verify.BALANCED,timeout_ms=3000)
        self.assertEqual(r["status"],"VIOLATED")
        q.check_trace(r["trace"])

    def test_common_times_exclude_dropped_results(self):
        from evaluation.chc_phase_cost import rows
        info = {h:dict(shape="multi",group="test") for h in ("a","b")}
        point = dict(status="PROVED",elapsed_ms=3400,cpu_ms=3100,peak_kib=40,reason="proof")
        failed = dict(point,status="TIMEOUT",elapsed_ms=10000)
        stats = list(rows(info,dict(a=point,b=point),dict(a=dict(point,elapsed_ms=3000),b=failed),10000))
        self.assertEqual(len(stats),2)
        self.assertEqual(stats[0]["p_loss"],1)
        self.assertEqual(stats[0]["saved_seconds"],.4)
        self.assertEqual(stats[-1]["seconds_after"],13.)
