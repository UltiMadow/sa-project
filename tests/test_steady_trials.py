"""Historical gains must stay separate from the current primary results."""
from copy import deepcopy
from pathlib import Path
from unittest import TestCase

from evaluation import steady_load, steady_report as audit, steady_trials as trials
from evaluation.steady_trials import METHODS, MAIN, NEW, stage, rel, prior
from tests.test_context_trials import outcome


class MeasurementTests(TestCase):
    def setUp(self):
        self.info = {h:dict(input=h+".smt2") for h in "abcd"}
        self.groups = {"new-proof":{"a"},"lost-proof":{"b"},"lost-error":{"c"}}
        self.data = {m:dict(a=outcome("PROVED"),b=outcome("TIMEOUT",10000),
                            c=outcome("VIOLATED"),d=outcome("UNKNOWN",10000)) for m in METHODS}
        self.data[NEW].update(a=outcome("TIMEOUT",10000), b=outcome("PROVED",50))

    def test_retest_cannot_patch_primary(self):
        runs = [self.data,deepcopy(self.data),deepcopy(self.data)]
        runs[1][NEW]["a"] = outcome("PROVED",30)
        runs[2][NEW]["a"] = outcome("PROVED",40)
        row = audit.retention(self.info,self.groups,runs)[0]
        self.assertEqual(row[NEW],"TIMEOUT")
        self.assertEqual(row[NEW+"_primary_ms"],10000)
        self.assertEqual(row[NEW+"_hits"],2)
        self.assertEqual(row[NEW+"_median_ms"],40)
        with self.assertRaises(ValueError):
            audit.retention(self.info,self.groups,runs[:2])

    def test_contradictory_history_is_rejected(self):
        for m in METHODS:
            self.data[m]["c"] = outcome("PROVED")
        with self.assertRaises(ValueError):
            audit.retention(self.info,self.groups,[self.data]*3)

    def test_total_cost_includes_both_gains_and_losses(self):
        parts = audit.components(self.data,set(self.info),MAIN)
        self.assertEqual([r["n"] for r in parts],[1,1,1,1])
        delta = prior.delta(self.info,self.data,MAIN,NEW,set(self.info))
        self.assertAlmostEqual(sum(r["delta_s"] for r in parts),delta["wall_delta_s"])
        self.assertEqual((delta["proof_gain"],delta["proof_loss"]),(1,1))

    def test_snapshot_and_rotation(self):
        cfg = rel.protocol("repeat",METHODS[1:]+METHODS[:1],["a"])
        cfg.update(driver=stage.base.sha(Path(trials.trials.__file__)),source=dict(audit.SOURCES))
        audit.validate(cfg,["a"],1)
        with self.assertRaises(ValueError):
            audit.validate(cfg,["a"],2)
        with self.assertRaises(ValueError):
            audit.validate(cfg,["b"],1)
        cfg["source"][MAIN] = audit.CANDIDATE
        with self.assertRaises(ValueError):
            audit.validate(cfg,["a"],1)

    def test_previous_panel_and_fifteen_items(self):
        info,*_ = rel.cohort()
        groups,panel = trials.historical(info)
        self.assertEqual(len(panel),36)
        self.assertEqual([len(ids) for ids in groups.values()],[11,3,1])
        self.assertTrue(set.union(*groups.values())<=panel)
        extra,history = steady_load.panel(info)
        self.assertEqual(groups,history)
        self.assertEqual(len(extra),20)
        self.assertTrue(set.union(*groups.values())<=set(extra))

    def test_overhead_keeps_import_inside_process_time(self):
        for batch in self.data.values():
            for obs in batch.values():
                obs["import_ms"] = 10
        total = audit.overhead(self.data)[0]
        self.assertEqual(total["n"],1)
        self.assertEqual(total["baseline_import_s"],.01)
        self.assertEqual(total["baseline_elapsed_s"],.1)

    def test_repetition_summary_charges_timeouts(self):
        obs = [dict(status="TIMEOUT",elapsed_ms=10000,cpu_ms=9000,import_ms=500),
               dict(status="VIOLATED",elapsed_ms=1000,cpu_ms=900,import_ms=100)]
        self.assertEqual(steady_load.timing(obs),
                         dict(solved=1,import_median_ms=300,cpu_share=.9,wall_s=11.))
