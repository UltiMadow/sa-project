"""Check E1/E2 cohort, matched jobs and HOLA-only diagnostic attribution."""

import json
from unittest import TestCase

from evaluation import chc_regions as study, chc_regions_report as report, chc_hola31 as hola
from evaluation.chc_regions import E1,E2,METHODS,pairs,netbsd


def miss(method,t=0,cpu=0,h="test"):
    return dict(dict.fromkeys(pairs.FIELDS,""),method=method,trial=str(t),cpu=str(cpu),
                sha256=h,status="TIMEOUT",elapsed_ms="10000",cpu_ms="9900",reason="wall time limit")


class RegionsStudyTests(TestCase):
    def test_preselected_cohort_and_balanced_order(self):
        data,focus = study.history()
        self.assertEqual(len(data),805)
        self.assertEqual(len(focus),7)
        self.assertIn(study.HOLA,focus)
        self.assertIn(netbsd.TARGET,focus)
        jobs = list(study.order(focus,range(1,pairs.TRIALS+1)))
        for h in focus:
            ms = [order for key,t,order in jobs if key==h]
            self.assertEqual(ms.count(METHODS),len(ms)//2)
            self.assertEqual(ms.count(METHODS[::-1]),len(ms)//2)

    def test_pair_order_and_cpu_validation(self):
        a,b = map(miss,METHODS)
        report.validate([a,b],["test"],[0],[0,1])
        for rows in ([a],[b,a],[a,dict(b,cpu="1")],[a,dict(b,cpu_ms="nan")]):
            with self.assertRaises(ValueError):
                report.validate(rows,["test"],[0],[0,1])

    def test_all_differences_relative_to_archived_e1_trigger_repeats(self):
        history = {h:{E1:v} for h,v in zip("abcde",("TIMEOUT","PROVED","VIOLATED","PROVED","PROVED"))}
        rows = [dict(sha256=h,status=v) for h,v in zip("abcde",("PROVED","TIMEOUT","UNKNOWN","PROVED","TIMEOUT"))]
        self.assertEqual(study.changes(history,{"e"},rows+rows),{"a","b","c"})

    def test_hola_and_netbsd_schedules_are_separate(self):
        cpus = [0,2,4,6]
        records = [miss(m,t,c,netbsd.TARGET) for group in study.slot_order(cpus)
                   for c,t,ms in group for m in ms]
        report.validate(records,[],(),cpus,slots=True)
        with self.assertRaises(ValueError):
            report.validate([dict(records[0],sha256=study.HOLA)]+records[1:],[],(),cpus,slots=True)
        for batch in hola.schedule(cpus):
            self.assertEqual(sum(arms==hola.ARMS for _,_,arms in batch),len(cpus)//2)
        self.assertEqual(set(m for b in hola.schedule(cpus) for _,_,ms in b for m in ms),set(hola.ARMS))

    def test_paired_timeouts_do_not_inflate_success(self):
        a,b = map(miss,METHODS)
        row = report.paired([a,dict(a,status="PROVED",elapsed_ms="5000")],[b,b])
        self.assertEqual(row["first_only"],1)
        self.assertEqual(row["neither"],1)
        self.assertEqual(row[E1+"_mean_ms"],7500)
        self.assertEqual(row[E2+"_solved"],0)

    def test_hola_budget_guard_has_its_own_stop_reason(self):
        stats = dict(mask_rounds=1,mask_samples=1,mask_columns=20,cutpoints=2,
                     stop="no hypothesis",refinement_stop="insufficient time",elapsed_ms=12)
        row = dict(cpu=0,trial=1,arm="trace",status="TIMEOUT",cpu_ms=9500,elapsed_ms=10000,
                   location=dict(meta={},stats=stats,steps=[dict(teacher=2,select=5)]))
        self.assertEqual(report.hola_row(row)["stop"],"insufficient time")
        row["location"]["meta"]["certificate"] = 1
        self.assertEqual(report.hola_row(row)["stop"],"certificate")

    def test_empty_followup_cohort_is_allowed(self):
        report.validate([],set(),range(1,pairs.EXTRA+1),[0,2])

    def test_formula_audit_rejects_mismatched_frames(self):
        cfg = json.loads((study.ARCHIVE/"settings.json").read_text())
        obj = json.loads((study.ARCHIVE/"encoding.json").read_text())
        steps = report.encoding.validate(obj,cfg)
        self.assertTrue(steps)
        steps[0]["equal_frames"] = 1
        with self.assertRaisesRegex(ValueError,"encoding"):
            report.encoding.validate(obj,cfg)

    def test_settings_and_full_archive(self):
        cfg,info,data,focus,repeats,normal,high,diag = report.analyze(study.ARCHIVE)
        self.assertEqual(len(info),805)
        self.assertEqual(set(info),set(data[E2]))
        for m in METHODS:
            self.assertEqual(len(repeats[m,study.HOLA]),pairs.TRIALS)
        self.assertEqual(len(diag),4*len(cfg["cpus"])*hola.REPEATS)
        self.assertEqual({r["sha256"] for r in diag},{study.HOLA})
        with self.assertRaisesRegex(ValueError,"invalid HOLA"):
            report.validate_hola(cfg,[dict(diag[0],sha256=netbsd.TARGET),*diag[1:len(diag)//2]])
        cfg["methods"][E2]["timeout_ms"] += 1
        with self.assertRaisesRegex(ValueError,"incomparable"):
            report.settings(cfg,False)

    def test_hola_local_transition_is_one_round_with_two_selectors(self):
        cfg = json.loads((study.ARCHIVE/"settings.json").read_text())
        rows = [json.loads(s) for s in (study.ARCHIVE/"hola.jsonl").read_text().splitlines()]
        loc = next(r["location"] for r in rows if r["location"]["stats"].get("local_rounds"))
        steps = loc["steps"]
        self.assertEqual(len(steps),loc["stats"]["mask_rounds"])
        local = [step for step in steps if "local" in step]
        self.assertEqual(len(local),loc["stats"]["local_rounds"])
        self.assertIn("select",local[0])
        self.assertTrue(all("select" not in step for step in local[1:]))
        local[0].pop("local")
        with self.assertRaisesRegex(ValueError,"budget or path"):
            report.validate_hola(cfg,rows)

    def test_mutated_hola_ceiling_is_rejected(self):
        cfg = json.loads((study.ARCHIVE/"settings.json").read_text())
        rows = [json.loads(s) for s in (study.ARCHIVE/"hola.jsonl").read_text().splitlines()]
        rows[0]["location"]["meta"]["adjusted"] += 100
        with self.assertRaisesRegex(ValueError,"budget"):
            report.validate_hola(cfg,rows)
