"""Paired measurement, terminal stage attribution, and fixed-cohort regression tests."""

import csv
import json
from unittest import TestCase
from unittest.mock import patch

from evaluation import chc_elastic as run, chc_elastic_report as report
from evaluation.chc_elastic import A, D


def undecided(method, cpu="2"):
    row = dict.fromkeys(run.FIELDS,"")
    return dict(row,method=method,cpu=cpu,cpu_ms="9635.4",status="TIMEOUT",reason="wall time limit",
                elapsed_ms="10000",trial="1",sha256="a")


class MeasurementTests(TestCase):
    def test_slot_assignment_is_distinct_and_in_range(self):
        self.assertEqual(run.affinity(range(16),8),list(range(0,16,2)))
        self.assertEqual(run.affinity({2,4,6,8,10},2),[2,6])
        for size in (0,3):
            with self.assertRaises(ValueError):
                run.affinity([0,2],size)

    def test_all_repeat_pairs_have_balanced_order(self):
        ids = set("1234567")
        batches = [list(run.order(ids,i)) for i in range(1,11)]
        for j,h in enumerate(sorted(ids)):
            self.assertTrue(all(batch[j][0]==h for batch in batches))
            self.assertEqual([batch[j][-1] for batch in batches].count((A,D)),5)

    def test_current_versus_historical_differences_are_included_once(self):
        prior = {h:{A:"PROVED"} for h in "abcd"}
        rows = [dict(sha256=h,status=verdict) for h,verdict in
                (("a","TIMEOUT"),("b","PROVED"),("c","TIMEOUT"),("c","TIMEOUT"),("d","UNKNOWN"))]
        self.assertEqual(run.changes(prior,{"a"},rows),{"c","d"})

    def test_worker_pins_both_members_in_sequence(self):
        with patch.object(run,"solve_one",side_effect=["r","s"]) as step:
            result = run.pair(("abc",b"input",2,(D,A),{D:"dp",A:"ap"}))
        self.assertEqual(result,["r","s"])
        self.assertEqual([call.args for call in step.call_args_list],
                         [(("abc",b"input"),"dp",D,2),(("abc",b"input"),"ap",A,2)])

    def test_repeat_cohort_is_selected_from_the_earlier_archive(self):
        prior,focus = run.history()
        self.assertEqual(len(prior),805)
        self.assertEqual({prior[h]["family"] for h in focus},
                         {"hola/03","hola/21","hola/31","vmt-chc-benchmarks/nest-len",
                          "vmt-chc-benchmarks/netbsd_loop_int","llreve/upcount","reve/011"})


class ReportTests(TestCase):
    def test_invalid_cpu_and_incomplete_pairs_fail(self):
        pair = [undecided(D),undecided(A)]
        report.validate_pairs(pair,["a"],[1],[2])
        for bad in (pair[:1],pair[::-1],pair*2,[pair[0],undecided(A,"4")],
                    [dict(pair[0],cpu_ms="nan"),pair[1]]):
            with self.assertRaises(ValueError):
                report.validate_pairs(bad,["a"],[1],[2,4])

    def test_ungranted_and_overlong_continuation_fail(self):
        for method,cap,used in ((A,32,391),(D,32,417),(D,160,515),(D,0,385)):
            with self.subTest(method=method,cap=cap,used=used):
                pair = [undecided(D),undecided(A)]
                pair[int(method==A)]["details"] = json.dumps(
                    {"location_stats":dict(mask_rounds=used,block_rounds=cap)})
                with self.assertRaisesRegex(ValueError,"continuation"):
                    report.validate_pairs(pair,["a"],[1],[2])

    def test_failed_context_then_successful_fallback_not_attributed_to_context(self):
        row = dict(details=json.dumps({"pair_stats":{"contexts":{"rounds":435,
                   "stop":"time budget exhausted"},"stop":"proved"}}))
        self.assertEqual(report.continuation(row),0)
        row = dict(details=json.dumps({"location_stats":{"mask_rounds":401,"stop":"proved"}}))
        self.assertEqual(report.continuation(row),401)

    def test_failed_repeats_are_included_in_time_and_never_stable_successes(self):
        miss = undecided(A)
        win = dict(miss,status="PROVED",elapsed_ms="1000")
        stats = report.summary([miss,win])
        self.assertEqual(stats["median_ms"],5500)
        self.assertEqual(stats["mixed"],1)
        self.assertEqual(report.summary([miss]*10)["all_solved"],0)
        self.assertEqual(report.summary([win]*10)["all_solved"],1)

    def test_reject_mismatched_experiment(self):
        cfg = json.loads((run.ARCHIVE/"settings.json").read_text())
        for field,change in (("timeout_ms",12000),("address_space",123),
                             ("dev_sha256","other"),("workers",100)):
            bad = {**cfg,"methods":{**cfg["methods"],D:{**cfg["methods"][D],field:change}}}
            with self.assertRaises(ValueError):
                report.settings(bad)
        for bad in (dict(cfg,cpus=[1,1]),dict(cfg,order="different"),
                    dict(cfg,frozen="other"),dict(cfg,trials=1)):
            with self.assertRaises(ValueError):
                report.settings(bad)

    def test_archive_matches_the_full_development_cohort(self):
        report.analyze(run.ARCHIVE,None,0)
        with (run.ARCHIVE/"stability.csv").open() as f:
            rows = list(csv.DictReader(f))
        fixed = [r for r in rows if r["focus"]=="1"]
        self.assertEqual(len(fixed),7)
        self.assertEqual({int(r["trials"]) for r in fixed},{10})
        for row in rows:
            self.assertEqual(sum(int(row[k]) for k in ("A_only","D_only","both","neither")),
                             int(row["trials"]))
