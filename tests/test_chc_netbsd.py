"""Regression tests for isolated NetBSD context diagnostics."""

import ast
from collections import Counter
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

import z3

from evaluation import chc_netbsd as run, chc_netbsd_report as report
from evaluation.chc_netbsd_probe import Recorder
from loopinv import relational


class NetBSDTests(TestCase):
    def test_balanced_on_each_cpu_and_in_each_batch(self):
        for cpus in (list(range(0,16,2)),list(range(16))):
            batches = list(run.schedule(cpus))
            for batch in batches:
                self.assertEqual(Counter(m for _,m,_ in batch),{m:len(cpus)//4 for m in run.MODES})
            for cpu in cpus:
                self.assertEqual(Counter(m for b in batches for i,m,_ in b if i==cpu),
                                 {m:run.REPEATS for m in run.MODES})

    def test_memo_does_not_change_syntax_or_leak_between_certificates(self):
        x,y = z3.Ints("x y")
        term = x-y
        root = z3.Or(z3.And(term<=2,y==1),z3.And(term<=1,y==2))
        original = relational._syntax
        rec = Recorder(None,None,"memo")

        # The probe targets frozen D, which recursed through relational._syntax.
        # Model that interface at an AND node without depending on the current
        # solver's internal recursion or requiring a full Git checkout.
        def convert(expr, names, *, congruences=False):
            if z3.is_and(expr):
                return ast.BoolOp(ast.And(),[relational._syntax(e,names) for e in expr.children()])
            return original(expr,names,congruences=congruences)

        with patch.object(relational,"_syntax",convert):
            for expr in (z3.And(root,root),z3.And(root,root,term==0)):
                want = ast.unparse(original(expr,{x,y}))
                got = ast.unparse(rec.syntax(convert,expr,{x,y}))
                self.assertEqual(want,got)
                self.assertEqual(rec.cert["hits"],1)
                self.assertEqual(rec.cert["misses"],len(expr.children()))
                self.assertIs(relational._syntax,convert)

    def test_memo_restores_converter_after_exception(self):
        original = relational._syntax
        rec = Recorder(None,None,"memo")
        with self.assertRaises(ValueError):
            rec.syntax(original,z3.Int("not_in_scope"),set())
        self.assertIs(relational._syntax,original)

    def test_measures_an_interrupted_query_without_false_solver_time(self):
        rec = Recorder(SimpleNamespace(deadline=0),None,"trace")
        def fail():
            raise TimeoutError
        dest = {"queries":[]}
        with self.assertRaises(TimeoutError):
            rec.query(dest,"cert_init",fail)
        q, = dest["queries"]
        self.assertEqual(q["answer"],"interrupted")
        self.assertEqual(q["smt"],0)
        self.assertEqual(rec.error,"cert_init")

    def test_budget_stop_is_not_reported_as_a_round_cap(self):
        row = dict(stop="round limit",refinement_stop="insufficient time",interrupted="")
        self.assertEqual(report.stop_reason(row),"insufficient time")
        self.assertEqual(report.stop_reason(dict(row,interrupted="step")),"step")
        self.assertEqual(report.stop_reason(dict(row,refinement_stop="")),"round limit")

    def test_window_cost_uses_actual_induction_queries(self):
        seed = dict(regions=4,encode=2,queries=[dict(kind="init",ms=5,smt=3)])
        check = dict(regions=6,encode=4,queries=[dict(kind="step",ms=6,smt=4)])
        self.assertEqual(report.window_cost([seed])["step"],"")
        self.assertEqual(report.window_cost([seed,check]),dict(regions=5,encode=3,step=6,inner=4))

    def test_nearest_rank(self):
        self.assertEqual(report.percentile(range(1,21),.95),19)

    def test_imbalance_and_foreign_input_are_rejected(self):
        cfg = run.config([0,2,4,6])
        with self.assertRaisesRegex(ValueError,"incomplete"):
            report.validate(cfg,[])
        rows = [dict(cpu=i,mode=m,trial=t,sha256="other")
                for b in run.schedule(cfg["cpus"]) for i,m,t in b]
        with self.assertRaisesRegex(ValueError,"invalid result"):
            report.validate(cfg,rows)

    def test_instrumentation_cannot_grant_time_in_the_control(self):
        c = dict(meta={},stats={"rounds":1},cert={},steps=[{}],changes=[[1,"certificate",100,999]])
        with self.assertRaisesRegex(ValueError,"unexpected budget"):
            report.validate_context(dict(context=c,mode="trace"))

    def test_frozen_source_matches_elastic_development_snapshot(self):
        import json
        cfg = json.loads((run.elastic.ARCHIVE/"settings.json").read_text())
        self.assertEqual(cfg["methods"][run.elastic.D]["solver_sha256"],run.SOURCE)
        self.assertEqual(run.elastic.history()[0][run.TARGET]["input"],run.NAME)

    def test_both_archived_cohorts(self):
        for name,count in (("standard",128),("loaded",256)):
            records = report.analyze(run.ARCHIVE/name)
            self.assertEqual(len(records),count)
            self.assertEqual({r["sha256"] for r in records},{run.TARGET})
            certs = [r["context"]["cert"] for r in records
                     if r["mode"]=="memo" and r["status"]=="PROVED"]
            self.assertTrue(certs)
            self.assertTrue(all(c["hits"]>0 and c["misses"]>0 for c in certs))
