"""Paired comparisons and pre-specified vs exploratory retests."""
from unittest import TestCase
from copy import deepcopy
from pathlib import Path

from evaluation import context_trials as trials
from evaluation.context_report import CANDIDATE, validate, delta, stability
from evaluation.context_trials import METHODS, stage
from evaluation.hull_release import EARLY, SOURCE_SHA, protocol


def outcome(v, t=100):
    return dict(status=v,elapsed_ms=t,cpu_ms=t)


class TrialTests(TestCase):
    def setUp(self):
        self.info = {h:dict(input=h+".smt2") for h in "abc"}
        self.data = {m:dict(a=outcome("PROVED"),b=outcome("VIOLATED"),c=outcome("TIMEOUT",10000))
                     for m in METHODS}

    def test_retest_set_accepts_five_way_early_hull_cohort(self):
        self.assertEqual(trials.rel.changed(self.data),set())
        self.data[METHODS[2]]["a"] = outcome("TIMEOUT",10000)
        self.assertEqual(trials.rel.changed(self.data),{"a"})
        with self.assertRaises(ValueError):
            trials.rel.changed({})

    def test_changed_proofs_do_not_cancel_out(self):
        m = METHODS[1]
        self.data[m].update(a=outcome("TIMEOUT",10000), b=outcome("VIOLATED",90), c=outcome("PROVED",150))
        out = delta(self.info,self.data,EARLY,m,set("abc"))
        self.assertEqual((out["proof_gain"],out["proof_loss"],out["error_loss"]),(1,1,0))
        self.assertEqual(out["common"],1)
        self.assertEqual(out["common_delta_s"],-.01)
        self.assertEqual(out["wall_delta_s"],.04)

    def test_shared_conflict_rejected(self):
        self.data[METHODS[-1]]["a"] = outcome("VIOLATED")
        with self.assertRaises(ValueError):
            delta(self.info,self.data,EARLY,METHODS[-1],set("abc"))
        with self.assertRaises(ValueError):
            stability(self.info,[self.data]*3,list("abc"),set("a"))

    def test_retest_keeps_misses_and_fixed_cohort(self):
        second = deepcopy(self.data)
        second[EARLY]["c"] = outcome("PROVED")
        rows,summary = stability(self.info,[self.data,second,self.data],list("abc"),set("ab"))
        fixed = next(r for r in summary if r["method"]==EARLY and r["cohort"]=="fixed")
        whole = next(r for r in summary if r["method"]==EARLY and r["cohort"]=="all")
        self.assertEqual((fixed["success"],fixed["sometimes"]),(6,0))
        self.assertEqual((whole["success"],whole["sometimes"]),(7,1))
        self.assertEqual(next(r["sequence"] for r in rows if r["method"]==EARLY and
                              r["sha256"]=="c"),"TIMEOUT PROVED TIMEOUT")
        self.assertEqual(self.data[EARLY]["c"]["status"],"TIMEOUT")

    def test_frozen_baseline_and_rotated_order(self):
        cfg = protocol("repeat",METHODS[1:]+METHODS[:1],["a"])
        cfg.update(source={m:SOURCE_SHA if m==EARLY else CANDIDATE for m in METHODS},
                   driver=stage.base.sha(Path(trials.__file__)))
        validate(cfg, ["a"],1)
        with self.assertRaises(ValueError):
            validate(cfg, ["a"],2)
        with self.assertRaises(ValueError):
            validate(cfg, ["a","b"],1)
        cfg["source"][EARLY] = CANDIDATE
        with self.assertRaises(ValueError):
            validate(cfg, ["a"],1)
