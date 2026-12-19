"""A captured collision guides a checked restart, never an unconditional fact."""
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

from loopinv import contexts,disjunctions,verify
from loopinv.chc import parse_chc
from loopinv.ice import Budget
from loopinv.provenance import Recorder
from tests.test_chc_paths import SAFE,EXAMPLES
from tests.test_refinement import PARITY


class FirstConflictTests(TestCase):
    def attempt(self,p,keep=True,rec=None,history=()):
        first = SimpleNamespace(history=history,guard_basis=((),()))
        with patch.object(disjunctions,"learn",return_value=None):
            proof,stats,extra = disjunctions.attempt(
                p.loop,first,True,Budget(5000),multiguard=True,lazy=True,deferred=True,
                keep_conflict=keep,reuse_pairs=True,provenance=rec)
        self.assertFalse(extra)
        if proof:
            p.check_invariant(proof[1])
        return proof,stats

    def test_captured_path_with_real_spurious_transition(self):
        program = parse_chc(SAFE)
        proof,stats = self.attempt(program)
        self.assertGreater(stats["first_conflict"],0)
        self.assertNotIn("rebuild",stats)
        self.assertIn("local partitions",proof[0])
        self.assertGreater(stats["partitions"]["restarts"],0)

    def test_projection_keeps_original_rebuild(self):
        for keep,limit in ((False,8),(True,1)):
            with patch.object(contexts,"MAX_BITS",limit):
                _,stats = self.attempt(parse_chc(SAFE),keep,history=EXAMPLES)
            self.assertNotIn("first_conflict",stats)
            self.assertIn("rebuild",stats)

    def test_external_recorder_is_preserved(self):
        rec = Recorder()
        _,stats = self.attempt(parse_chc(SAFE),rec=rec)
        self.assertIsNotNone(rec.log["collision"])
        self.assertEqual(stats["first_conflict"],len(rec.log["events"]))

    def test_verified_before_collision(self):
        proof,stats = self.attempt(parse_chc(PARITY))
        self.assertEqual(proof[0],contexts.REASON)
        self.assertFalse({"first_conflict","rebuild","partitions"} & stats.keys())
        self.assertIn(verify.FIRST_CONFLICT,verify.PAIR_CACHE_PROFILES)


class ProbeTests(TestCase):
    def test_interrupt_is_not_a_completed_restart(self):
        from evaluation.chc_context_probe import describe
        item = describe(dict(method="context-reuse",sha256="sample",
                             details=dict(restarts=[[3,"interrupted",32.0],[5,"round limit",80.1]],
                                          filters=[[1,2,3,1.0]],stats={"first_conflict":0})),
                        {"input":"sample"})
        self.assertEqual(item["restart_count"],2)
        self.assertEqual(item["finished"],1)
        self.assertEqual(item["probes"],3)
        self.assertEqual(item["capture"],0)

    def test_missing_event_is_not_a_recorded_collision(self):
        from evaluation.chc_context_probe import describe
        item = describe(dict(method="context-reuse",sha256="sample",details=None),{"input":"sample"})
        self.assertIsNone(item["capture"])
        self.assertEqual(item["stop"],"timeout")

    def test_shared_losses_exclude_out_of_group_and_paired_changes(self):
        from evaluation.chc_drift import shared_losses
        p,v,t = (dict(status=s) for s in ("PROVED","VIOLATED","TIMEOUT"))
        old = dict(a=p,b=v,c=t,d=v)
        runs = dict(first=dict(a=p,b=t,c=t),second=dict(a=t,b=t,c=t))
        self.assertEqual(shared_losses(old,runs),["b"])
