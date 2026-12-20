"""Synthetic fixtures for the F2 tables, bootstrap and evidence accounting."""
from copy import deepcopy
import ast
import json
from pathlib import Path
import tempfile
from unittest import TestCase
from unittest.mock import patch

from evaluation import formal_dev as runner, formal_metrics as stats, formal_report as report, formal_witness as witness
from evaluation.formal_dev import MAIN, BMC, P, V, METHODS
from tests.test_formal_dev import sample


def fixture():
    info = {h:dict(input=h+".smt2",label=k,shape=s,group=g)
            for h,k,s,g in [("a","sat_validated","mixed","1"), ("b","sat","mixed","1"),
                             ("c","unsat","multi","2"), ("d","placeholder","integer","3")]}
    data = {}
    for h in info:
        data[h] = {}
        for i,m in enumerate(METHODS):
            status = {"a":P,"b":"TIMEOUT","c":V,"d":"UNKNOWN"}[h]
            if m==BMC and status==P or m=="ice-dt" and status==V:
                status = "UNKNOWN"
            data[h][m] = dict(sample(h,m,pos=i),status=status,reason="demo",phase="probe",
                              elapsed_ms=10000 if status=="TIMEOUT" else 500,
                              cpu_ms=9900 if status=="TIMEOUT" else 450,
                              certificate=json.dumps({"depth":1,"states":[[],[]]}))
    return info, data


class FormalReportTests(TestCase):
    def setUp(self):
        self.info,self.data = fixture()

    def test_reference_disagreement_and_conservative_result(self):
        other = deepcopy(self.data)
        other["a"][MAIN]["status"] = V
        disputes = report.conflicts(self.info,[self.data,other])
        self.assertEqual(disputes,{"a":"contradiction reference-conflict"})
        r = stats.score(self.info,self.data,sorted(self.info),MAIN,disputes)
        self.assertEqual((r["raw_solved"],r["solved"],r["proved"]),(2,1,0))
        self.assertEqual((r["rate"],r["proof_pct"],r["detection_pct"]),(25,0,100))
        self.assertEqual(r["par2_s"],15.125)

    def test_scopes_and_directions(self):
        ids = sorted(self.info)
        r = stats.score(self.info,self.data,ids,MAIN)
        self.assertEqual((r["safe"],r["errors"],r["weak"],r["validated"]),(2,1,1,1))
        self.assertEqual((r["rate"],r["proof_pct"],r["detection_pct"]),(50,50,100))
        self.assertEqual((r["wall_s"],r["par2_s"]),(11.5,10.25))
        self.assertEqual(stats.score(self.info,self.data,ids,BMC)["proof_pct"],"")
        self.assertEqual(stats.score(self.info,self.data,ids,"ice-dt")["detection_pct"],"")
        self.data["d"][MAIN]["status"] = P
        r = stats.score(self.info,self.data,ids,MAIN)
        self.assertEqual((r["weak_hits"],r["proved"],r["solved"]),(1,1,3))
        self.assertAlmostEqual(r["group_pct"],83.33333)

    def test_pair_gains_losses_and_common_cost(self):
        self.data["a"][MAIN]["status"] = "TIMEOUT"
        self.data["b"][MAIN]["status"] = P
        self.data["c"][MAIN]["elapsed_ms"] = 200
        diff,changes = stats.pair(self.info,self.data,sorted(self.info),stats.BASE,MAIN)
        self.assertEqual((diff["gain_proof"],diff["loss_proof"],diff["error"],diff["neither"]),(1,1,1,1))
        self.assertEqual(diff["common_delta_s"],-.3)
        self.assertEqual(diff["error_delta_pct"],-60)
        self.assertEqual([c["change"] for c in changes],["loss_proof","gain_proof"])

    def test_pair_bootstrap_resamples_whole_groups(self):
        self.data["a"][MAIN]["status"] = "TIMEOUT"
        self.data["b"][MAIN]["status"] = P
        for m in ("spacer","ice-dt"):
            outcome = stats.bootstrap(self.info,self.data,m,times=100)
            self.assertEqual((outcome["low_pp"],outcome["high_pp"]),(0,0))
            self.assertEqual(outcome["groups"],1 if m=="ice-dt" else 3)
        self.data["a"][MAIN]["status"] = P
        outcome = stats.bootstrap(self.info,self.data,"ice-dt",times=100)
        self.assertEqual(outcome["main_delta_pp"],50)

    def test_repeats_never_replace_primary(self):
        repeat = deepcopy(self.data)
        repeat["b"][MAIN]["status"] = P
        rounds = [self.data,repeat,repeat]
        detail,rows = stats.stability(self.info,rounds,{"b"},{"a","b"})
        r = next(r for r in rows if r["panel"]=="fixed" and r["method"]==MAIN)
        self.assertEqual((r["primary"],r["hits"],r["sometimes"]),(0,2,1))
        self.assertEqual(self.data["b"][MAIN]["status"],"TIMEOUT")
        self.assertEqual(len(detail),4*8)

    def test_bad_trace_and_external_evidence(self):
        self.assertEqual(stats.error_cases(self.info,self.data)[0]["main_depth"],1)
        self.data["c"][MAIN]["certificate"] = '{"states":[[]],"depth":1}'
        with self.assertRaises(ValueError):
            stats.error_cases(self.info,self.data)
        _,certs,_ = report.diagnostics(self.info,[fixture()[1]],{})
        self.assertEqual(next(r for r in certs if r["method"]=="spacer")["replayable"],0)
        self.assertEqual(next(r for r in certs if r["method"]==MAIN)["replayable"],2)

    def test_read_only_tables_and_html_payload(self):
        self.data["a"][MAIN]["reason"] = "</script><div>"
        self.data["b"]["spacer"]["status"] = P
        self.data["b"]["spacer"]["reason"] = "native"
        repeats = [self.data]*3
        with tempfile.TemporaryDirectory() as tmp, patch.object(runner,"previous",return_value=({"a"},{"a","c"})):
            folder = Path(tmp)
            for path in (folder,folder/"repeat1",folder/"repeat2"):
                path.mkdir(exist_ok=True)
                for f in ["config.json","events.jsonl",*(f"cpu{c}.jsonl" for c in range(8))]:
                    (path/f).touch()
            with patch("builtins.print"):
                report.artifacts(folder,repeats,self.info,True)
                report.artifacts(folder,repeats,self.info,False)
            self.assertNotIn("</script><div>",(folder/"comparison.html").read_text())
            (folder/"paired.csv").write_text("corrupt")
            with self.assertRaisesRegex(ValueError,"paired.csv"):
                report.artifacts(folder,repeats,self.info,False)

    def test_opposite_normals_are_removed_as_one_direction(self):
        text = ("(x0 == 1 and x1 + x2 - 2*x3 <= 0 and x2 <= 7) or "
                "(x0 == 0 and -2*x1 - 2*x2 + 4*x3 <= -2)")
        results = list(witness.weakenings(text))
        self.assertEqual(len(results),1)
        direction, terms, formula = results[0]
        self.assertEqual(dict(direction),{"x1":1,"x2":1,"x3":-2})
        self.assertEqual(len(terms),2)
        self.assertNotIn("x3",formula)
        self.assertIn("x2 <= 7",formula)
        combined, = witness.weakenings(text+" or (x0 == 1 and x1+x2+x3<=3)",together=True)
        self.assertEqual(len(combined[1]),3)
        self.assertNotIn("x3",combined[2])
        self.assertEqual(list(witness.weakenings("x1*x2+x3<=0")),[])
        self.assertEqual(witness.direction(ast.parse("x1<=x2",mode="eval").body),())

    def test_time_skew_removes_whole_blocks_only_in_sensitivity(self):
        events = [dict(seconds=2,time=5,completed=1,load=[8]),
                  dict(seconds=5,time=900,completed=2,load=[16])]
        self.data["a"][MAIN]["cpu_ms"] = 2000
        gaps,cases,rows = report.timing(events,self.info,self.data,set())
        self.assertEqual(gaps[0]["diff_s"],892)
        self.assertEqual([r["sha256"] for r in cases],["a"])
        self.assertEqual({r["n"] for r in rows},{3})
        self.assertEqual(len(rows),13)
        self.assertEqual(self.data["a"][MAIN]["status"],P)

    def test_frozen_metadata(self):
        info = report.reference()
        self.assertEqual(len(info),805)
        self.assertEqual(len(set(stats.ORDER)),len(METHODS))
        self.assertEqual(stats.NAMES[MAIN],"LoopInv")
