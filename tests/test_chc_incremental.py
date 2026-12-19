"""Check the paired E2/E3 study, its single-history audit and its archived data."""

import json
from unittest import TestCase

from evaluation import chc_incremental as run, chc_incremental_report as report
from evaluation import chc_mask_study as study
from evaluation.chc_incremental import E2,E3,HOLA,METHODS,pairs


def miss(method,t=0,cpu=0,h=HOLA):
    return dict(dict.fromkeys(pairs.FIELDS,""),method=method,trial=str(t),cpu=str(cpu),
                sha256=h,status="TIMEOUT",elapsed_ms="10000",cpu_ms="9800",reason="wall time limit")


class IncrementalStudyTests(TestCase):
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
                    [dict(a,details=json.dumps({"location_stats":{"edge_visits":0}})),b]):
            with self.assertRaises(ValueError):
                report.validate(bad,[HOLA],[0],[0,2])

    def test_mixed_repeats_cover_even_shared_changes(self):
        prev = {h:{E2:k} for h,k in zip("abcd",("TIMEOUT","PROVED","VIOLATED","PROVED"))}
        rows = [dict(sha256=h,status=s) for h,s in zip("abcd",("PROVED","TIMEOUT","UNKNOWN","PROVED"))]
        self.assertEqual(run.changes(prev,{"a"},rows+rows),{"b","c"})
        report.validate([],set(),range(1,pairs.EXTRA+1),[0])

    def test_dedicated_load_is_cpu_paired_and_balanced(self):
        cpus = [0,2,4,6]
        jobs = [miss(m,t,c) for batch in run.waves(cpus) for c,t,ms in batch for m in ms]
        for cpu in cpus:
            first = [v["method"] for v in jobs[::2] if int(v["cpu"])==cpu]
            self.assertEqual(first.count(E2),first.count(E3))
        report.validate(jobs,[HOLA],(),cpus,slots=True)
        for bad in (jobs[2:],jobs[::-1],[dict(jobs[0],sha256="other")]+jobs[1:]):
            with self.assertRaises(ValueError):
                report.validate(bad,[HOLA],(),cpus,slots=True)

    def test_paired_disagreements_and_capped_mean(self):
        a,b = map(miss,METHODS)
        x,y = [dict(v,status="PROVED",elapsed_ms="5000") for v in (a,b)]
        row = report.paired([a,x,x,a],[b,y,b,y])
        self.assertEqual([row[k] for k in ("both","neither","E2_only","E3_only")],[1]*4)
        self.assertEqual(row[E2+"_mean_ms"],7500)
        self.assertEqual(row[E3+"_proved"],2)

    def test_prefix_audit_recomputes_results_and_work(self):
        trace = dict(input=HOLA,size=4,pos=["0x2"],neg=["0x3"],edges=[["0x4","0x1"]],
                     counts=[[0,0,0],[0,1,0],[0,1,1],[1,1,1]])
        trace["rows"] = list(study.compare(trace))
        self.assertEqual([r["selected"] for r in trace["rows"]],["0x0","0x1","0x2","0x5"])
        report.validate_prefixes(trace)
        for k,v in (("visits",99),("selected","0x3"),("full_ns",0)):
            rows = trace["rows"][:-1]+[dict(trace["rows"][-1],**{k:v})]
            with self.assertRaises(ValueError):
                report.validate_prefixes(dict(trace,rows=rows))
        with self.assertRaises(ValueError):
            report.validate_prefixes(dict(trace,counts=trace["counts"][::2]))

    def test_archive_verifies_and_both_versions_keep_equal_limits(self):
        inputs = report.analyze(run.ARCHIVE)
        cfg,info,data,focus,repeats,regular,loaded,light,diag,trace = inputs
        self.assertEqual(data[E2].keys(),info.keys())
        self.assertEqual(data[E3].keys(),info.keys())
        self.assertEqual(len(regular),len(diag))
        self.assertEqual(len(light),2*run.TRIALS*len(cfg["cpus"][::2]))
        self.assertEqual(len(loaded),2*run.TRIALS*len(cfg["load"]))
        self.assertGreater(len(trace["counts"]),1)
        cfg["methods"][E3]["timeout_ms"] += 1
        with self.assertRaises(ValueError):
            report.settings(cfg,False)
