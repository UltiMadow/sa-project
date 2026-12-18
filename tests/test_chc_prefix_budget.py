"""Guard against biased filtering, differing controls and incomplete trials."""

from collections import Counter
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
import json
import csv
import subprocess
import sys

from evaluation import chc_prefix_budget as run, chc_prefix_budget_report as report
from evaluation import chc_prefix_stages as stages
from evaluation.chc_prefix_budget import A, B, E, METHODS


class PrefixExperimentTests(TestCase):
    def test_each_method_appears_in_each_position(self):
        jobs = list(run.schedule((i,b"") for i in range(6)))
        self.assertEqual([n for n,_,_ in jobs], [n//3 for n in range(18)])
        for i in range(3):
            self.assertEqual(Counter(m for _,_,m in jobs[i::3]),Counter({m:2 for m in METHODS}))

    def test_selection_keeps_targets_stable_controls_and_new_changes(self):
        ids = {"target","previous","change","same","v"}
        data = {m:{h:dict(status="TIMEOUT") for h in ids} for m in report.ALL}
        data[A]["change"] = dict(status="PROVED")
        data[E]["v"] = dict(status="VIOLATED")
        args = (None,ids,data,{"target"},{"previous"},None,None)
        self.assertEqual(report.selected(args), ids-{"same"})
        with self.assertRaisesRegex(ValueError,"incomplete"):
            report.validate(args,[])

    def test_stability_schedule_is_complete(self):
        jobs = list(report.schedule({"a","b","c","d"}))
        self.assertEqual(len(jobs),len(set(jobs)))
        self.assertEqual(len(jobs),4*3*report.TRIALS)
        for i in range(0,len(jobs),3):
            self.assertEqual({m for _,m,_ in jobs[i:i+3]},set(METHODS))
            self.assertEqual(len({(h,t) for h,_,t in jobs[i:i+3]}),1)

    def test_frontend_and_scheduling_controls(self):
        jobs = list(stages.schedule(["1","2","3"], A, B))
        self.assertEqual(len(set(jobs)), 9)
        for pos in range(3):
            self.assertEqual({p for _,p in jobs[pos::3]}, {A,stages.FRONT,B})

    def test_measurement_child(self):
        root = Path(__file__).resolve().parents[1]
        raw = subprocess.check_output([sys.executable, "-I", "-B", stages.__file__,
                                       "--worker", root/"loopinv", root/"examples/relation_flag.smt2",
                                       B, "10000"],timeout=15)
        row = {}
        for raw_line in raw.splitlines():
            row.update(json.loads(raw_line))
        self.assertEqual(row["status"], "PROVED")
        self.assertGreater(row["location_ms"], 0)
        self.assertGreater(row["import_ms"], 0)
        self.assertGreater(row["check_ms"], 0)

    def test_coverage_of_previous_unstable_cohort(self):
        with (run.ARCHIVE/"stages.csv").open() as f:
            records = list(csv.DictReader(f))
        with (run.ARCHIVE/"comparison.csv").open() as f:
            ids = {r["sha256"] for r in csv.DictReader(f) if r["prior_change"]=="1"}
        self.assertEqual([(r["sha256"],r["profile"]) for r in records], list(stages.schedule(ids,A,B)))
        for row in records:
            self.assertFalse(row["profile"]!=B and
                any(float(row[k] or 0) for k in ("pairs_grant_ms","location_grant_ms")))

    def test_different_limit_or_snapshot_is_rejected(self):
        prior = json.loads((report.previous.run.ARCHIVE/"settings.json").read_text())
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            config = json.loads((run.ARCHIVE/"settings.json").read_text())
            for m,key,value in ((A,"solver_sha256","incorrect"),(E,"solver_sha256","incorrect"),
                                (B,"timeout_ms",11000),(B,"workers",1+config[A]["workers"])):
                bad = dict(config)
                bad[m] = dict(config[m],**{key:value})
                (root/"settings.json").write_text(json.dumps(bad))
                with self.assertRaises(ValueError):
                    report.config(root,prior)

    def test_archived_results(self):
        report.audit(run.ARCHIVE)
