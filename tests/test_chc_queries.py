"""Check the paired E4/E5 study, its fixed-history audit and its archived data."""

import json
import subprocess
import sys
from unittest import TestCase

from evaluation import chc_queries as run, chc_query_report as report
from evaluation import chc_query_study as study
from evaluation.chc_queries import E4,E5,HOLA,METHODS,pairs


def miss(method,t=0,cpu=0,h=HOLA):
    return dict(dict.fromkeys(pairs.FIELDS,""),method=method,trial=str(t),cpu=str(cpu),
                sha256=h,status="TIMEOUT",elapsed_ms="10000",cpu_ms="9800",reason="wall time limit")


class QueryStudyTests(TestCase):
    def test_prespecified_dev_and_order(self):
        previous,focus = run.history()
        self.assertEqual(len(previous),805)
        self.assertEqual(len(focus),7)
        self.assertIn(HOLA,focus)
        jobs = list(run.order(focus,range(1,pairs.TRIALS+1)))
        for h in focus:
            orders = [ms for key,_,ms in jobs if key==h]
            self.assertEqual(orders.count(METHODS),pairs.TRIALS//2)
            self.assertEqual(orders.count(METHODS[::-1]),pairs.TRIALS//2)

    def test_unpaired_or_mistagged_measurements_are_rejected(self):
        a,b = map(miss,METHODS)
        report.validate([a,b],[HOLA],[0],[0,2])
        for bad in ([a],[b,a],[a,dict(b,cpu="2")],[a,dict(b,cpu_ms="inf")],
                    [dict(a,details=json.dumps({"location_stats":{"edge_hits":0}})),b]):
            with self.assertRaises(ValueError):
                report.validate(bad,[HOLA],[0],[0,2])

    def test_mixed_repeats_cover_even_shared_changes(self):
        prev = {h:{E4:k} for h,k in zip("abcd",("TIMEOUT","PROVED","VIOLATED","PROVED"))}
        rows = [dict(sha256=h,status=s) for h,s in zip("abcd",("PROVED","TIMEOUT","UNKNOWN","PROVED"))]
        self.assertEqual(run.changes(prev,{"a"},rows+rows),{"b","c"})
        report.validate([],set(),range(1,pairs.EXTRA+1),[0])

    def test_dedicated_load_is_cpu_paired_and_balanced(self):
        cpus = [0,2,4,6]
        jobs = [miss(m,t,c) for batch in run.waves(cpus) for c,t,ms in batch for m in ms]
        for cpu in cpus:
            first = [v["method"] for v in jobs[::2] if int(v["cpu"])==cpu]
            self.assertEqual(first.count(E4),first.count(E5))
        report.validate(jobs,[HOLA],(),cpus,slots=True)
        for bad in (jobs[2:],jobs[::-1],[dict(jobs[0],sha256="other")]+jobs[1:]):
            with self.assertRaises(ValueError):
                report.validate(bad,[HOLA],(),cpus,slots=True)

    def test_paired_disagreements_and_capped_mean(self):
        a,b = map(miss,METHODS)
        x,y = [dict(v,status="PROVED",elapsed_ms="5000") for v in (a,b)]
        row = report.paired([a,x,x,a],[b,y,b,y])
        self.assertEqual([row[k] for k in ("both","neither","E4_only","E5_only")],[1]*4)
        self.assertEqual(row[E4+"_mean_ms"],7500)
        self.assertEqual(row[E5+"_proved"],2)

    def test_edge_counts_and_arm(self):
        good = dict(edge_checks=5,edge_hits=1,edge_reuses=2,edge_solvers=2,edge_fresh=1,edge_sat=3,
                    mask_rounds=4,mask_samples=3)
        report.counters(good,E5)
        for bad,m in ((good,E4),(dict(good,edge_reuses=4),E5),(dict(good,edge_sat=1),E5),
                      (dict(good,edge_hits=-1),E5),(dict(mask_rounds=1),E5)):
            with self.assertRaises(ValueError):
                report.counters(bad,m)

    def test_matching_query_history_and_corrupt_witness(self):
        trace = dict(input=HOLA,profile=E5,x=["x"],y=["y"],live=[0],
                     edges=[[None,0,"(= y 0)"],[0,0,"(= y (+ x 1))"]],
                     candidates=[dict(inv=["(>= x 0)"],failed=None),
                                 dict(inv=["(>= x 0)"],failed=None),
                                 dict(inv=["(<= x 1)"],failed=[0,0])])
        trace["rows"] = list(study.compare(trace))
        report.validate_trace(trace)
        row = trace["rows"][1]
        self.assertEqual(row["cached_checks"],0)
        self.assertEqual(row["persistent_checks"],2)
        self.assertEqual(row["fresh_checks"],2)
        trace["rows"][-1]["witnesses"][0] = ((0,(1,)),(0,(0,)))
        with self.assertRaisesRegex(ValueError,"invalid counterexample"):
            report.validate_trace(trace)

    def test_corrupt_transition_and_wrong_edge_rejected(self):
        trace = dict(input=HOLA,profile=E4,x=["x"],y=["y"],live=[0],
                     edges=[[None,0,"(= y 0)"]],
                     candidates=[dict(inv=["(>= x 1)"],failed=None)])
        with self.assertRaisesRegex(ValueError,"first failing edge"):
            list(study.compare(trace))
        with self.assertRaisesRegex(ValueError,"invalid query edge"):
            list(study.decode(dict(trace,edges=[[None,1,"true"]])))

    def test_spawned_report_does_not_preload_working_solver(self):
        # A fresh replay worker needs to import loopinv from the pinned package.
        subprocess.run([sys.executable, "-c",
                        "import sys, evaluation.chc_query_report\n"
                        "assert 'loopinv' not in sys.modules"], check=True)

    def test_aggregate_archive(self):
        cfg,info,data,focus,repeats,groups,diag,histories = report.analyze(run.ARCHIVE)
        for m in METHODS:
            self.assertEqual(data[m].keys(),info.keys())
        self.assertEqual(len(groups[HOLA][0]),len(diag[HOLA]))
        self.assertEqual(len(groups[HOLA][1]),2*run.TRIALS*len(cfg["load"]))
        self.assertEqual(len(groups[HOLA][2]),2*run.TRIALS*len(cfg["cpus"][::2]))
        self.assertEqual([h["profile"] for h in histories],list(METHODS))
        cfg["methods"][E5]["timeout_ms"] += 1
        with self.assertRaises(ValueError):
            report.settings(cfg,False)
