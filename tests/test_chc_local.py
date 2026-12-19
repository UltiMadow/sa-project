"""Check the paired E3/E4 study, its single-history audit and its archived data."""

import json
from unittest import TestCase

from evaluation import chc_local as run, chc_local_report as report
from evaluation import chc_local_study as study, chc_local_cross as cross
from evaluation.chc_local import E3,E4,HOLA,METHODS,pairs


def miss(method,t=0,cpu=0,h=HOLA):
    return dict(dict.fromkeys(pairs.FIELDS,""),method=method,trial=str(t),cpu=str(cpu),
                sha256=h,status="TIMEOUT",elapsed_ms="10000",cpu_ms="9800",reason="wall time limit")


class LocalStudyTests(TestCase):
    def test_prespecified_dev_and_order(self):
        previous,focus = run.history()
        self.assertEqual(len(previous),805)
        self.assertEqual(len(focus),7)
        self.assertIn(HOLA,focus)
        self.assertIn(run.NETBSD,focus)
        self.assertEqual(len(study.targets()),2)
        jobs = list(run.order(focus,range(1,pairs.TRIALS+1)))
        for h in focus:
            orders = [ms for key,_,ms in jobs if key==h]
            self.assertEqual(orders.count(METHODS),pairs.TRIALS//2)
            self.assertEqual(orders.count(METHODS[::-1]),pairs.TRIALS//2)

    def test_unpaired_or_mistagged_measurements_are_rejected(self):
        a,b = map(miss,METHODS)
        report.validate([a,b],[HOLA],[0],[0,2])
        for bad in ([a],[b,a],[a,dict(b,cpu="2")],[a,dict(b,cpu_ms="inf")],
                    [dict(a,details=json.dumps({"location_stats":{"local_reused":0}})),b]):
            with self.assertRaises(ValueError):
                report.validate(bad,[HOLA],[0],[0,2])

    def test_mixed_repeats_cover_even_shared_changes(self):
        prev = {h:{E3:k} for h,k in zip("abcd",("TIMEOUT","PROVED","VIOLATED","PROVED"))}
        rows = [dict(sha256=h,status=s) for h,s in zip("abcd",("PROVED","TIMEOUT","UNKNOWN","PROVED"))]
        self.assertEqual(run.changes(prev,{"a"},rows+rows),{"b","c"})
        report.validate([],set(),range(1,pairs.EXTRA+1),[0])

    def test_dedicated_load_is_cpu_paired_and_balanced(self):
        cpus = [0,2,4,6]
        jobs = [miss(m,t,c) for batch in run.waves(cpus) for c,t,ms in batch for m in ms]
        for cpu in cpus:
            first = [v["method"] for v in jobs[::2] if int(v["cpu"])==cpu]
            self.assertEqual(first.count(E3),first.count(E4))
        report.validate(jobs,[HOLA],(),cpus,slots=True)
        for bad in (jobs[2:],jobs[::-1],[dict(jobs[0],sha256="other")]+jobs[1:]):
            with self.assertRaises(ValueError):
                report.validate(bad,[HOLA],(),cpus,slots=True)

    def test_paired_disagreements_and_capped_mean(self):
        a,b = map(miss,METHODS)
        x,y = [dict(v,status="PROVED",elapsed_ms="5000") for v in (a,b)]
        row = report.paired([a,x,x,a],[b,y,b,y])
        self.assertEqual([row[k] for k in ("both","neither","E3_only","E4_only")],[1]*4)
        self.assertEqual(row[E3+"_mean_ms"],7500)
        self.assertEqual(row[E4+"_proved"],2)

    def test_distinct_specialists_cannot_exchange_inputs(self):
        cohorts = list(run.cohorts([0,2,4,6],list(range(8))))
        self.assertEqual(len({name for name,_,_ in cohorts}),6)
        self.assertEqual([len(c) for _,h,c in cohorts if h==HOLA],[4,8,2])
        for name,h,cpus in cohorts:
            jobs = [miss(m,t,c,h) for batch in run.waves(cpus) for c,t,ms in batch for m in ms]
            report.validate(jobs,[h],(),cpus,slots=True)
            with self.assertRaises(ValueError):
                report.validate(jobs,[run.NETBSD if h==HOLA else HOLA],(),cpus,slots=True)

    def test_prefix_audit_recomputes_the_ordered_pairs_and_reuse(self):
        trace = dict(input=HOLA,natural=True,size=9,blocks=[[0,9,1,4]],
                     pos=["0x7","0x61"],neg=["0x67"],edges=[["0x7","0x67"]],
                     counts=[[2,1,0],[2,1,1]])
        trace["rows"] = list(study.compare(trace))
        self.assertEqual(trace["rows"][0]["choices"],[(1,5)])
        self.assertIsNone(trace["rows"][1]["choices"])
        report.validate_prefixes(trace)
        for k,v in (("reused",99),("choices",[]),("full_ns",0)):
            rows = trace["rows"][:-1]+[dict(trace["rows"][-1],**{k:v})]
            with self.assertRaises(ValueError):
                report.validate_prefixes(dict(trace,rows=rows))
        with self.assertRaises(ValueError):
            report.validate_prefixes(dict(trace,blocks=[[0,9,1,3]]))

    def test_crossover_balances_cpu_order_and_instrumentation(self):
        cpus = list(range(16))
        plan = list(cross.schedule(cpus))
        for wave in plan:
            for arm in cross.ARMS:
                self.assertEqual(sum((m,timed)==arm for _,_,m,timed in wave),4)
        for cpu in cpus:
            for trial in (1,2):
                jobs = [(m,timed) for wave in plan for c,t,m,timed in wave if c==cpu and t==trial]
                self.assertCountEqual(jobs,cross.ARMS)
        self.assertIn("proved",cross.audit(run.ARCHIVE))

    def test_archive_and_resource_limits(self):
        inputs = report.analyze(run.ARCHIVE)
        cfg,info,data,focus,repeats,groups,diag,traces = inputs
        for m in METHODS:
            self.assertEqual(data[m].keys(),info.keys())
        for h in (HOLA,run.NETBSD):
            self.assertEqual(len(groups[h][0]),len(next(report.probes(inputs,h))[2]))
            self.assertEqual(len(groups[h][1]),2*run.TRIALS*len(cfg["load"]))
            self.assertEqual(len(groups[h][2]),2*run.TRIALS*len(cfg["cpus"][::2]))
        self.assertEqual(len(diag[run.NETBSD]),len(diag[HOLA])+4*len(cfg["load"]))
        cfg["methods"][E4]["timeout_ms"] += 1
        with self.assertRaises(ValueError):
            report.settings(cfg,False)
        diag[run.NETBSD][0]["context"]["meta"]["caches"]["cache_atoms"] = False
        with self.assertRaises(ValueError):
            report.validate_diag(cfg,diag)
