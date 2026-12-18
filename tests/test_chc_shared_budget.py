"""Fair arm assignment, frozen inputs, accounting and stability checks."""

from collections import Counter
import csv
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from evaluation import chc_shared_budget as run, chc_shared_budget_report as report
from evaluation.chc_shared_budget import A, F, B, C, METHODS
from evaluation import chc_shared_stages as probe


class StudyTests(TestCase):
    def test_complete_rotating_blocks(self):
        jobs = list(run.schedule((i,b"") for i in range(8)))
        self.assertEqual([i for i,_,_ in jobs], [i//4 for i in range(32)])
        for k in range(4):
            self.assertEqual(Counter(m for _,_,m in jobs[k::4]), Counter({m:2 for m in METHODS}))

    def test_frontend_arm_uses_the_A_policy_and_B_package(self):
        packages = {A:"A", F:"B", B:"B", C:"C"}
        item = ("digest",b"")
        with patch.object(run.bench, "evaluate", return_value={"method":A}) as worker:
            self.assertEqual(run.evaluate(item,F,packages)["method"], F)
            worker.assert_called_once_with(item,method=A,package=packages[B])
        self.assertEqual(run.STRATEGY,{A:A,F:A,B:B,C:C})

    def test_include_previous_and_current_variation_even_if_C_loses(self):
        ids = {"fixed","target","lost","new","unchanged"}
        data = {m:{h:dict(status="TIMEOUT") for h in ids} for m in report.ALL}
        data[A]["lost"] = dict(status="VIOLATED")
        data[C]["new"] = dict(status="PROVED")
        inputs = (None,ids,data,{"target"},{"fixed"},None,None)
        selected = report.selected(inputs)
        self.assertEqual(selected,ids-{"unchanged"})
        jobs = list(report.schedule(selected))
        self.assertEqual(len(jobs), len(selected)*4*report.TRIALS)
        self.assertEqual(len(jobs),len(set(jobs)))
        with self.assertRaisesRegex(ValueError,"incomplete"):
            report.validate(inputs,[])

    def test_profile_and_limit_checks(self):
        prior = json.loads((report.previous.run.ARCHIVE/"settings.json").read_text())
        config = json.loads((run.ARCHIVE/"settings.json").read_text())
        with TemporaryDirectory() as tmp:
            folder = Path(tmp)
            for m,k,v in ((F,"strategy",B),(F,"solver_sha256",run.A_SOURCE),
                          (A,"solver_sha256",run.B_SOURCE),(C,"timeout_ms",12000),
                          (B,"workers",config[A]["workers"]+1)):
                bad = {**config,m:{**config[m],k:v}}
                (folder/"settings.json").write_text(json.dumps(bad))
                with self.assertRaises(ValueError):
                    report.config(folder, prior)

    def test_archive_and_cohort(self):
        report.audit(run.ARCHIVE)
        with (run.ARCHIVE/"comparison.csv").open() as f:
            records = list(csv.DictReader(f))
        self.assertEqual(len(records),805)
        self.assertEqual(sum(int(r["target"]) for r in records),5)
        self.assertEqual(sum(int(r["prior_change"]) for r in records),44)


class AccountingTests(TestCase):
    def test_unused_part_can_be_reissued(self):
        record = dict(profile=C,status="PROVED",prefix_complete=1,prefix_ms=100,
                      **probe.fields_for(dict(limit_ms=2500,remaining_ms=300,
                         granted_ms={"retry":2000,"context":1500},spent_ms={"retry":1000,"context":1200})))
        report.check_account(record)
        for k,v in (("prefix_complete",0),("prefix_ms",350),("remaining_ms",500),
                    ("context_granted_ms",1600),("retry_spent_ms",-2),("profile",A)):
            with self.subTest(field=k),self.assertRaises(ValueError):
                report.check_account({**record,k:v})

    def test_invalid_stage_is_rejected(self):
        with self.assertRaisesRegex(ValueError,"unrecognized"):
            probe.fields_for(dict(limit_ms=2500,granted_ms={"unknown":300},spent_ms={}))

    def test_real_measurement_child(self):
        root = Path(__file__).resolve().parents[1]
        output = subprocess.check_output([sys.executable,"-I","-B",probe.__file__,"--worker",
                                          root/"loopinv",root/"examples/relation_flag.smt2",C,"10000"],
                                         timeout=15)
        row = dict(profile=C)
        for line in output.splitlines():
            row.update(probe.fields_for(json.loads(line)))
        self.assertEqual(row["status"],"PROVED")
        report.check_account(row)
