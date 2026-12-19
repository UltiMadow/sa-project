"""Checks on paired-resource accounting, status integrity and report denominators."""

import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from evaluation import chc_stage_report as report
from evaluation.chc_stage import run
from loopinv import verify
from loopinv.chc import parse_chc
from tests.test_chc_paths import SAFE


class StageTests(unittest.TestCase):
    def setUp(self):
        self.tmp = TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.folder = Path(self.tmp.name)
        self.info = {"a":dict(label="sat",group="one",input="a.smt2"),"b":dict(label="unsat",group="two",input="b.smt2")}
        self.methods = ["m","n"]
        config = dict(dev=run.chc26.PARTITIONS["dev"],limit_as=run.base.LIMIT_AS,limit_ms=10000,
                      timer=run.base.sha(Path(run.__file__)),runner=run.base.sha(Path(report.stage.__file__)),
                      worker=run.base.sha(Path(run.layers.__file__)),cpus=[0,1],ids="dev",
                      source=dict(m="a",n="b"),methods=self.methods)
        (self.folder/"config.json").write_text(json.dumps(config))
        self.data = [[dict(method=m,sha256=h,order=j,cpu=i,status="TIMEOUT",elapsed_ms=10000,
                           cpu_ms=9990,peak_kib=1024) for j,m in enumerate(ms)]
                     for i,(h,ms) in enumerate(zip(self.info,[self.methods,self.methods[::-1]]))]
        self.data[0][0].update(status="PROVED",elapsed_ms=250,certificate="True",evidence="rule-model")

    def check(self):
        (self.folder/"runs.jsonl").write_text("".join(json.dumps(batch)+"\n" for batch in self.data))
        return report.read(self.folder,self.info)[1]

    def test_measures(self):
        data = self.check()
        stats = report.stats(data["m"],self.info,10000)
        self.assertEqual(stats["fast"],1)
        self.assertEqual(stats["groups"],50)
        self.assertEqual(stats["par2"],10.125)
        self.assertIn("新增证明 0",report.report(self.info,data,10000))

    def test_incomplete_or_duplicated(self):
        self.data.pop()
        with self.assertRaises(ValueError):
            self.check()
        self.data *= 2
        with self.assertRaises(ValueError):
            self.check()

    def test_timing_and_cpu(self):
        for k,x in (("elapsed_ms",10001),("cpu",1),("order",0),("status","ERROR")):
            row = self.data[0][1]
            saved = row[k]
            row[k] = x
            with self.assertRaises(ValueError):
                self.check()
            row[k] = saved

    def test_missing_or_conflicting_evidence(self):
        self.data[0][0]["certificate"] = ""
        with self.assertRaises(ValueError):
            self.check()
        self.data[0][0].update(certificate="bad",evidence="trace",status="VIOLATED")
        with self.assertRaises(ValueError):
            self.check()

    def test_profiles_preserve_decisions(self):
        for m in verify.ZONE_PROFILES:
            for extra,status in (("","PROVED"),("(assert (R false false 1))","VIOLATED")):
                p = parse_chc(SAFE+extra)
                result = verify.solve(p.loop,m,timeout_ms=3000)
                self.assertEqual(result["status"],status)
                if status=="PROVED":
                    p.check_invariant(result["invariant"])
                else:
                    p.check_trace(result["trace"])
