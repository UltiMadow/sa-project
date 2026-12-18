"""Diagnostic selection, interruption safety, and stage comparison."""

from unittest import TestCase
from unittest.mock import patch

from evaluation import chc_search_traces as run, chc_search_report as report
from evaluation import chc_search_metrics as metrics, chc_search_frontier as frontier


def location(samples, rounds, stop="no hypothesis", **data):
    stats = dict(mask_samples=samples, mask_rounds=rounds, stop=stop)
    return dict(status="TIMEOUT", events=[dict(stage="locations", stats=stats, **data)])


class SearchDiagnosticsTests(TestCase):
    def test_selection_is_independent_of_external_outcomes(self):
        row = {m:"PROVED" for m in run.METHODS}
        row.update({m+"_repeats":"" for m in run.METHODS})
        self.assertFalse(run.fluctuates(dict(row, spacer="TIMEOUT")))
        self.assertTrue(run.fluctuates(dict(row, **{run.A+"_repeats":"2"})))
        self.assertTrue(run.fluctuates(dict(row, **{run.A:"TIMEOUT"})))

    def test_schedule_ids_and_caps(self):
        ids = sorted([*run.CAPS,"a","b","c","d"])
        plan = list(run.schedule(ids))
        self.assertEqual(sum(len(jobs) for _,_,jobs in plan),134)
        for mode, _, jobs in plan:
            if mode == "fixed":
                self.assertEqual(set(jobs),{(h,c+i) for h,c in run.CAPS.items() for i in (0,1)})
            elif mode == "serial":
                self.assertEqual(len(jobs),1)
            else:
                self.assertEqual({h for h,_ in jobs},set(ids))

    def test_truncated_last_event_is_not_a_decision(self):
        data = b'{"import_ms":7}\n{"stage":"ice"}\n{"answer":{"status":"PROVED"'
        row = run.decode(data,10000,True)
        self.assertEqual(row["events"],[dict(stage="ice")])
        self.assertEqual(row["status"],"TIMEOUT")
        with self.assertRaises(ValueError):
            run.decode(data,1000,False)

    def test_wall_deadline_has_priority_over_completed_print(self):
        data = b'{"import_ms":7}\n{"answer":{"status":"PROVED","certificate":"T"}}\n'
        row = run.decode(data,10001,False)
        self.assertNotIn("certificate", row)
        self.assertEqual(row["status"],"TIMEOUT")

    def test_comparison_removes_time_affine_and_final_check(self):
        a = location(0,1,steps=[["affine",[2],None,27],["mask",[3],None,25],["mask",[8],None,10]])
        b = location(0,1,steps=[["mask",[3],None,3]])
        self.assertEqual(metrics.diff(a,b)["stage_diff"],"equal")
        self.assertEqual(metrics.first_diff([1],[1,2]),(2,"shorter"))

    def test_identical_candidate_can_have_different_witness(self):
        a = location(1,1,steps=[["mask",[3],[None,1],25]])
        b = location(1,1,steps=[["mask",[3],[None,2],23]])
        self.assertEqual(metrics.diff(a,b)["same_candidate"],1)
        self.assertEqual(metrics.diff(a,b)["stage_at"],1)

    def test_local_stop_taxonomy(self):
        self.assertEqual(metrics.stop_kind(location(384,384)),"round-cap")
        self.assertEqual(metrics.stop_kind(location(48,49)),"no-selection")
        partial = location(220,220)
        partial["events"].append(dict(stage="budget",more=False))
        self.assertEqual(metrics.stop_kind(partial),"progress-stop")
        cert = location(48,49,"time budget exhausted")
        cert["events"].append(dict(stage="certificate"))
        self.assertEqual(metrics.stop_kind(cert),"certificate-attempted")

    def test_abstract_overlap_never_becomes_a_trace(self):
        row = dict(status="TIMEOUT",events=[dict(stage="contexts",steps=[1,2],
                   stats=dict(stop="unsafe abstraction"))])
        reduced = frontier.summarize(row)
        self.assertEqual(metrics.stop_kind(reduced),"unsafe-abstraction")
        self.assertEqual(reduced["status"],"TIMEOUT")
        self.assertEqual(reduced["events"][0]["steps_count"],2)

    def test_incomplete_stream_rejected_before_analysis(self):
        with patch.object(run,"schedule",return_value=[("trace",1,[("id",0)])]):
            with self.assertRaisesRegex(ValueError,"schedule"):
                report.validate({},[],[],[])

    def test_exclusive_requires_a_confirmed_proof_and_three_misses(self):
        row = dict(input="file",family="f",group="g",shape="multi",label="sat",
                   spacer="TIMEOUT",golem="UNKNOWN",**{"ice-dt":"UNKNOWN",run.A:"PROVED",
                   run.A+"_phase":"masks",run.A+"_elapsed_ms":"1000"})
        table = {"a":row,"b":dict(row,golem="PROVED"),"c":dict(row,**{run.A:"TIMEOUT"})}
        self.assertEqual([r["sha256"] for r in report.exclusive(table)],["a"])
