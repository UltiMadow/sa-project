"""Cohort, costing and provenance checks for certificate caching experiments."""

import json
from unittest import TestCase

from evaluation import chc_cached as run, chc_cached_report as report
from evaluation.chc_cached import D, E, METHODS, netbsd, pairs


def timeout(method, trial=0, cpu=2, h="a"):
    row = dict.fromkeys(pairs.FIELDS,"")
    return dict(row,method=method,cpu=str(cpu),cpu_ms="9830",status="TIMEOUT",
                reason="wall time limit",elapsed_ms="10000",trial=str(trial),sha256=h)


class CachedStudyTests(TestCase):
    def test_schedule_balances_method_order_for_each_focus_input(self):
        prior,focus = run.history()
        self.assertEqual(len(prior),805)
        self.assertEqual(len(focus),7)
        self.assertIn(netbsd.TARGET,focus)
        jobs = list(run.order(focus,range(1,pairs.TRIALS+1)))
        for h in focus:
            orders = [ms for key,t,ms in jobs if key==h]
            self.assertEqual(orders.count(METHODS),pairs.TRIALS//2)
            self.assertEqual(orders.count(METHODS[::-1]),pairs.TRIALS//2)

    def test_slot_waves_swap_on_each_cpu(self):
        cpus = list(range(0,16,2))
        rows = []
        for batch in run.slot_order(cpus):
            self.assertEqual(sum(ms[0]==E for cpu,t,ms in batch),len(cpus)//2)
            rows += [timeout(m,t,cpu,netbsd.TARGET) for cpu,t,ms in batch for m in ms]
        report.validate(rows,[netbsd.TARGET],(),cpus,slots=True)
        for cpu in cpus:
            first = [r["method"] for r in rows[::2] if int(r["cpu"])==cpu]
            self.assertEqual(first.count(D),run.SLOT_TRIALS//2)
        for key,bad in (("cpu","3"),("trial","0"),("sha256","wrong")):
            corrupt = [dict(rows[0],**{key:bad}),*rows[1:]]
            with self.assertRaisesRegex(ValueError,"unexpected trials"):
                report.validate(corrupt,[netbsd.TARGET],(),cpus,slots=True)

    def test_reject_broken_pairs_and_invalid_cpu_time(self):
        a,b = map(timeout,METHODS)
        for pair in ([a],[b,a],[a,dict(b,cpu="4")],[a,dict(b,cpu_ms="nan")]):
            with self.assertRaises(ValueError):
                report.validate(pair,{"a"},[0],[2,4])

    def test_reject_unconfirmed_context_proof(self):
        a,b = map(timeout,METHODS)
        bad = dict(b,reason="Boolean contexts verified all three conditions",phase="pairs",
                   status="PROVED",details=json.dumps({"pair_stats":{"contexts":{"stop":"time"}}}))
        with self.assertRaisesRegex(ValueError,"unconfirmed context"):
            report.validate([a,bad],{"a"},[0],[2])

    def test_repeat_historical_losses_and_new_proofs_once(self):
        prior = {h:{D:s} for h,s in zip("abcde",("PROVED","TIMEOUT","TIMEOUT","VIOLATED","PROVED"))}
        main = [dict(sha256=h,status=s) for h,s in zip("abcde",("TIMEOUT","PROVED","TIMEOUT","UNKNOWN","TIMEOUT"))]
        self.assertEqual(run.changes(prior,{"e"},main+main),{"a","b","d"})

    def test_discordant_pairs_and_elapsed_including_timeouts(self):
        win = dict(timeout(E),status="PROVED",elapsed_ms="5000")
        miss = timeout(D)
        row = report.compare_pairs({D:[win,miss,win,miss],E:[miss,win,win,miss]})
        self.assertEqual([row[k] for k in ("D_only","E1_only","both","neither")],[1,1,1,1])
        self.assertEqual(row[D+"_mean_ms"],7500)
        self.assertEqual(row[E+"_mixed"],1)
        with self.assertRaises(ValueError):
            report.compare_pairs({D:[win],E:[miss,win]})

    def test_conditional_measurement_needs_identical_text(self):
        r = dict(source_sha256="a",chars=4,first="plain",plain_ms=3,cached_ms=1,
                 plain_sha256="output",cached_sha256="output")
        report.check_syntax([r],{"a":"True"})
        for bad in (dict(r,cached_sha256="changed"),dict(r,first="cached"),dict(r,cached_ms="nan")):
            with self.assertRaises(ValueError):
                report.check_syntax([bad],{"a":"True"})
        with self.assertRaises(ValueError):
            report.check_syntax([],{"a":"True"})

    def test_frozen_settings_and_equal_time_budget(self):
        cfg = json.loads((run.ARCHIVE/"settings.json").read_text())
        report.settings(cfg,False)
        for bad in (dict(cfg,frozen="other"),dict(cfg,load=[2,2]),dict(cfg,slot_trials=1)):
            with self.assertRaises(ValueError):
                report.settings(bad,False)
        cfg["methods"][E]["timeout_ms"] += 1
        with self.assertRaisesRegex(ValueError,"incomparable"):
            report.settings(cfg,False)

    def test_rebuild_archived_experiment(self):
        cfg,info,data,focus,repeats,normal,loaded = report.analyze(run.ARCHIVE)
        self.assertEqual(len(info),805)
        self.assertEqual(set(info),set(data[E]))
        self.assertEqual(len(focus),7)
        for m in METHODS:
            self.assertEqual(len(repeats[m,netbsd.TARGET]),pairs.TRIALS)
        for rows,cpus in ((normal,cfg["cpus"]),(loaded,cfg["load"])):
            self.assertEqual(len(rows),2*len(cpus)*run.SLOT_TRIALS)
            self.assertEqual({v["sha256"] for v in rows},{netbsd.TARGET})
