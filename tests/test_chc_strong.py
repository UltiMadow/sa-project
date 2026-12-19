"""Checks for frozen inputs, command lines, diagnosis and independent reporting."""

import subprocess
import sys
import unittest
from pathlib import Path

from evaluation import chc_strong as run
from evaluation import chc_strong_diagnosis as diag
from evaluation import chc_strong_report as report
from evaluation.chc_strong_details import collision, classify, depth_summary


class StrongBaselines(unittest.TestCase):
    def test_engine_flags(self):
        package = {run.E4:Path("before"), run.E5:Path("after")}
        for method in run.METHODS:
            cmd = run.command(method, package, "example.smt2")
            self.assertIn("--as=1073741824", cmd)
            self.assertIn("example.smt2", cmd)
            if method.startswith("golem-"):
                self.assertIn("--validate", cmd)
                engine = cmd[cmd.index("--engine")+1]
                self.assertEqual(engine, "imc,pdkind,spacer,split-tpa"
                                 if method==run.PORT else method[6:])
            if method == run.ELD:
                self.assertIn("-verifySolutions", cmd)
            if method in package:
                self.assertIn(package[method], cmd)
        with self.assertRaises(ValueError):
            run.command("golem-unknown", package, "example.smt2")

    def test_reject_invalid_native_evidence(self):
        def parse(method, answer, code=0):
            return run.parse(method, answer, b"", code, "/unused")["status"]
        ok = b"unsat\nInternal witness validation successful!\n"
        for m in ("golem-imc", run.PORT):
            self.assertEqual(parse(m,ok), "VIOLATED")
            self.assertEqual(parse(m,b"sat"), "ERROR")
            self.assertEqual(parse(m,ok,1), "ERROR")
            self.assertEqual(parse(m,ok,None), "TIMEOUT")
        self.assertEqual(parse(run.ELD, b"sat"), "PROVED")
        self.assertEqual(parse(run.ELD,b'unsat\n(error "out of memory")'), "ERROR")
        self.assertEqual(parse("spacer", b"unknown"), "UNKNOWN")

    def test_surviving_import_record_is_not_a_decision(self):
        ans = run.parse(run.E5, b'{"import_ms": 100.1}\n{"status":"PROVED"}', b"",None, "/tmp")
        self.assertEqual(ans["import_ms"],100.1)
        self.assertEqual(ans["status"], "TIMEOUT")

    def test_native_memory_controls_preserve_validation(self):
        for name in ("spacer", "golem-split-tpa", run.ELD):
            one = diag.retry_command(name, "test.smt2", 1)
            two = diag.retry_command(name, "test.smt2", 2)
            self.assertEqual(one, run.command(name, {run.E5:None}, "test.smt2"))
            self.assertIn("--as=2147483648", two)
            self.assertNotIn("--as=1073741824", two)
            self.assertEqual([x for x in one if "valid" in str(x) or "verify" in str(x)],
                             [x for x in two if "valid" in str(x) or "verify" in str(x)])
        self.assertIn("-Xmx1408m", two)
        with self.assertRaises(ValueError):
            diag.retry_command(run.PORT, "test.smt2", 1)

    def test_schedule_and_cohort(self):
        info, proofs, errors = diag.cohort()
        self.assertEqual((len(info),len(proofs),len(errors)),(805,105,2))
        self.assertFalse(proofs & errors)
        self.assertEqual({info[h]["label"] for h in proofs},{"sat","sat_validated"})
        self.assertEqual({info[h]["label"] for h in errors},{"unsat"})
        self.assertEqual({run.order(i)[0] for i in range(9)},set(run.SINGLE))
        plan = list(diag.schedule(list(range(16)),info,proofs,errors))
        jobs = [(h,m) for _,_,tasks in plan for h,_,modes in tasks for m in modes]
        self.assertEqual(len(set(jobs)),327)
        self.assertEqual(len(set(jobs)),len(jobs))
        self.assertEqual({h for h,m in jobs}, proofs | errors)
        self.assertEqual([len(g) for g in plan[-1][1]],[4]*4)

    def test_invalid_measurements(self):
        row = dict(elapsed_ms="10000",status="TIMEOUT",cpu_ms=30000,peak_kib=42)
        report.validate_result(row,10000)
        for bad in (dict(elapsed_ms=5000),dict(cpu_ms="nan"),dict(peak_kib=-7),dict(status="sat")):
            with self.assertRaises(ValueError):
                report.validate_result(dict(row,**bad),10000)
        with self.assertRaises(ValueError):
            report.evidence(dict(status="PROVED",method="golem-pdkind",
                                 evidence="native-answer",certificate=""))

    def test_checker_import_isolation(self):
        subprocess.run([sys.executable, "-c",
                        "import sys, evaluation.chc_strong_report\n"
                        "assert 'loopinv' not in sys.modules"], check=True)


class StrongDiagnostics(unittest.TestCase):
    @staticmethod
    def sample(points, **changes):
        r = dict(boolean=[0,1],chosen=[0],cuts=[-1,0,4],axes=[[2,None]],
                 bad=[1,0,3,4],points=points)
        return dict(r,**changes)

    def test_omitted_boolean(self):
        self.assertEqual(collision(self.sample([[1,1,3,4]]))["separation"],"bit")

    def test_exact_bound_and_missing_axis(self):
        self.assertEqual(collision(self.sample([[1,0,2,4]]))["separation"],"threshold")
        self.assertEqual(collision(self.sample([[1,0,3,2]]))["separation"],"axis")

    def test_split_and_counterexample_in_support(self):
        r = self.sample([[1,0,2,4],[1,1,3,4]])
        self.assertEqual(collision(r)["separation"],"split")
        r["points"].append(r["bad"])
        self.assertEqual(collision(r)["separation"],"same-point")

    def test_reject_unrelated_support_and_spurious_collision(self):
        with self.assertRaises(ValueError):
            collision(self.sample([[0,0,3,4]]))
        with self.assertRaises(ValueError):
            collision(self.sample([[1,0,0,4]]))

    def test_conflict_and_time_are_distinct(self):
        sec = dict(event="pairs",last="conflict",stats={"stop":"no hypothesis or round limit"})
        row = dict(status="TIMEOUT", events=[sec])
        self.assertEqual(classify(row,"mixed"),"conflict")
        sec["stats"]["stop"] = "verification: Z3 returned unknown (timeout)"
        self.assertEqual(classify(row,"mixed"),"time")
        self.assertEqual(classify(row,"multi"),"incomplete")
        self.assertEqual(classify(dict(row,status="PROVED"),"mixed"),"reproved")

    def test_depth_and_restart(self):
        events = [dict(event="search",n=1),dict(event="probe",n=1,depth=0,at_ms=300,found=False),
                  dict(event="search",n=2),dict(event="probe",n=2,depth=0,at_ms=11000,found=False),
                  dict(event="probe",n=2,depth=1,at_ms=15000,found=True)]
        row = dict(events=events,mode="depth",status="VIOLATED",elapsed_ms=16000,
                   cpu_ms=15800,peak_kib=300,limit_ms=120000)
        result = depth_summary(row)
        self.assertEqual([result[k] for k in ("unsat_10s","first_sat","repeated")],[0,1,1])
        events[-1]["depth"] = 2
        with self.assertRaises(ValueError):
            depth_summary(row)

    def test_archive(self):
        cfg, info, data, proofs, errors, probes = report.analyze(run.ARCHIVE)
        self.assertEqual(len(data),10)
        self.assertEqual(len(probes),327)
        self.assertEqual(set().union(*(set(data[m]) for m in data)),set(info))
        self.assertEqual(len(proofs | errors),107)
        with self.assertRaises(ValueError):
            report.validate_config(dict(cfg, timeout_ms=12000))
