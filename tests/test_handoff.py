"""Check both scheduler switches at the call sites, including their eligibility."""
from types import SimpleNamespace as Obj
from unittest import TestCase
from unittest.mock import patch

from evaluation import handoff_trials as trials
from loopinv import contexts,disjunctions,steady,verify
from loopinv.chc import parse_chc
from loopinv.ice import Budget
from tests.test_chc_paths import SAFE
from tests.test_context_trials import outcome


class HandoffTests(TestCase):
    def test_full_factorial(self):
        self.assertEqual(trials.SLOTS,8)
        self.assertEqual(set(trials.FACTORS.values()),{(0,0),(1,0),(0,1),(1,1)})
        self.assertEqual(trials.NEW,verify.HANDOFF_FLOW)
        self.assertEqual(trials.PROBE,verify.PROBE_FLOW)
        for mode,(probe,guard) in trials.FACTORS.items():
            self.assertIn(mode,verify.MIXED_PROFILES)
            self.assertEqual(mode in steady.PACED_PREFIX,bool(probe))
            self.assertEqual(mode in steady.EARLY_REPAIR,bool(guard))

    def test_prefix_switch_reaches_interleaver_only_on_wide_projection(self):
        for mode,(probe,_) in trials.FACTORS.items():
            for bits in (8,9):
                loop = Obj(state=range(40),bool_slots=range(bits),relation_arities=(40,))
                with patch.object(verify,"_live_search",side_effect=StopIteration) as enter:
                    with self.assertRaises(StopIteration):
                        verify.run_guided(loop,mode)
                policy = enter.call_args.args[3]
                self.assertEqual(policy.paced,bool(probe) and bits==9)
                self.assertEqual(policy.early_ms,1100 if bits==9 else 500)

    def test_handoff_requires_a_logged_collision(self):
        for mode,(_,guard) in trials.FACTORS.items():
            for bits,collision in [(8,True),(8,False),(9,True)]:
                first = Obj(history=[],guard_basis=((),()))
                loop = Obj(state=range(15),bool_slots=range(bits),relation_arities=(15,))
                def record(*args,**options):
                    log = options.get("provenance")
                    if log is not None:
                        log.log = dict(events=[1],collision=collision)
                with (patch.object(contexts,"attempt",side_effect=record),
                      patch.object(disjunctions,"GuardedSearch"),
                      patch.object(disjunctions,"learn",return_value=("test","True"))):
                    _,stats,_ = disjunctions.attempt(loop,first,True,Budget(8000),mixed=mode,
                        lazy=True,deferred=True,keep_conflict=True,multiguard=True)
                self.assertEqual(bool(stats.get("pace_guards")),bool(guard) and bits==8 and collision)

    def test_unsafe_candidate_has_to_replay(self):
        p = parse_chc(SAFE+"(assert (R false false 1))")
        for mode in trials.METHODS:
            result = verify.solve(p.loop,mode,timeout_ms=3000)
            self.assertEqual(result["status"],"VIOLATED")
            p.check_trace(result["trace"])

    def test_history_keeps_old_differences_and_new_unanimous_losses(self):
        info,*_ = trials.rel.cohort()
        groups,fixed,previous,_ = trials.history(info)
        self.assertEqual((len(fixed),len(previous)),(40,43))
        self.assertTrue(groups["paced_gain"]<=previous)
        self.assertTrue(groups["paced_loss"]<=previous)
        old = {trials.MAIN:{h:outcome("PROVED") for h in "abcd"}}
        data = {m:{h:outcome("PROVED") for h in "abcd"} for m in trials.METHODS}
        for r in data.values():
            r["b"] = outcome("TIMEOUT")
        data[trials.PROBE]["c"] = outcome("TIMEOUT")
        self.assertEqual(trials.selection({"a"},data,old),list("abc"))
