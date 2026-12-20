"""Tests for same-version comparisons, repeated trials and timing diagnostics."""
from copy import deepcopy
from pathlib import Path
from unittest import TestCase

from evaluation import paced_report as audit, paced_probe
from evaluation.paced_trials import (METHODS, MAIN, NEW, previous_batch, rel,
                                      report, stage, trials)
from tests.test_context_trials import outcome


class AuditTests(TestCase):
    def setUp(self):
        self.info = {h:dict(input=h+".smt2") for h in "abcde"}
        self.data = {m:dict(a=outcome("PROVED"),b=outcome("VIOLATED"),c=outcome("TIMEOUT",10000),
                            d=outcome("PROVED"),e=outcome("TIMEOUT",10000)) for m in METHODS}
        self.data[NEW].update(c=outcome("PROVED",210), d=outcome("TIMEOUT",10000))

    def test_cost_and_status_accounting(self):
        rows = audit.paired_cost(self.data,MAIN,NEW)
        self.assertEqual([r["n"] for r in rows],[1]*5)
        self.assertAlmostEqual(sum(r["delta_s"] for r in rows),.11)
        self.assertEqual(rows[2]["faster"],1)
        self.assertEqual(rows[3]["faster"],0)

    def test_stage_switch_comparisons_exclude_timeouts(self):
        for records in self.data.values():
            for h in ("a","b"):
                records[h].update(phase="ice",import_ms=20,ice_ms=50,queries=4,rounds=1)
        self.data[NEW]["b"].update(phase="early-bmc",elapsed_ms=70)
        stages = audit.stage_cost(self.data)
        self.assertEqual([r["n"] for r in stages],[1,1])
        self.assertAlmostEqual(sum(r["delta_s"] for r in stages),-.03)

    def test_historical_contradiction_is_not_an_improvement(self):
        self.data[NEW]["a"] = outcome("VIOLATED")
        with self.assertRaises(ValueError):
            audit.paired_cost(self.data,MAIN,NEW)

    def test_fixed_panel_excludes_adaptive_retests(self):
        extra = deepcopy(self.data)
        extra[NEW]["d"] = outcome("PROVED")
        runs = [self.data,extra,extra]
        rows = audit.repeated_summary(runs,set("abd"),{"d"})
        self.assertEqual([r["historical_proofs"] for r in rows if r["method"]==NEW],[0,1,1])
        self.assertEqual([r["success"] for r in rows if r["method"]==NEW],[2,3,3])
        row = audit.historical_table(self.info,{"old":{"d"}},runs,self.data,["d"])[0]
        self.assertEqual((row[NEW],row[NEW+"_hits"],row["steady16"]),("TIMEOUT",2,"PROVED"))

    def test_exactly_eight_distinct_cpus_and_snapshot_hashes(self):
        cfg = rel.protocol("repeat",METHODS[2:]+METHODS[:2],list("ab"))
        cfg.update(cpus=list(range(8)),source=dict(audit.SOURCES),driver=stage.base.sha(Path(trials.__file__)))
        audit.validate(cfg,list("ab"),2)
        for cpus in (list(range(7)),[0]*8,list(range(16))):
            with self.assertRaises(ValueError):
                audit.validate(dict(cfg,cpus=cpus),list("ab"),2)
        with self.assertRaises(ValueError):
            audit.validate(cfg,list("ab"),1)
        cfg["source"][MAIN] = audit.CANDIDATE
        with self.assertRaises(ValueError):
            audit.validate(cfg,list("ab"),2)

    def test_debug_panel_only_uses_old_data(self):
        info,*_ = rel.cohort()
        groups,_,old = previous_batch(info)
        keys = paced_probe.panel(info,old)
        self.assertEqual(len(set(keys)),28)
        self.assertTrue(set.union(*groups.values())<=set(keys))
        self.assertTrue(set(keys)<=info.keys())
