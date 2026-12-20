"""Round accounting, monotone labels and matched scheduling contrasts."""
from copy import deepcopy
from itertools import permutations
from pathlib import Path
from unittest import TestCase

from evaluation import handoff_probe as probe, handoff_report as audit
from evaluation.handoff_trials import (MAIN, PROBE, BOTH, NEW, METHODS,
                                       history, rel, trials, stage)
from tests.test_context_trials import outcome


class FactorialTests(TestCase):
    def setUp(self):
        self.info = {h:dict(input=h+".smt2") for h in "abc"}
        self.data = {m:dict(a=outcome("PROVED"),b=outcome("VIOLATED"),
                            c=outcome("TIMEOUT",10000)) for m in METHODS}

    def test_contrasts_hold_the_other_switch_fixed(self):
        for m in (NEW,BOTH):
            self.data[m]["c"] = outcome("PROVED",8000)
        for m in (PROBE,BOTH):
            self.data[m]["b"] = outcome("VIOLATED",50)
        rows = audit.contrasts(self.data,set(self.info),"example")
        self.assertEqual([r["proved"] for r in rows],[0,0,1,1])
        self.assertEqual([r["violated"] for r in rows],[0]*4)
        self.assertEqual([r["wall_s"] for r in rows],[-.05,-.05,-2,-2])

    def test_late_hit_does_not_replace_primary_miss(self):
        extra = deepcopy(self.data)
        extra[NEW]["c"] = outcome("PROVED",500)
        runs = [self.data,extra,extra]
        row = audit.trace(self.info,runs,["c"],{"old":{"c"}},self.data,{"c":"guard"})[0]
        self.assertEqual((row[NEW],row[NEW+"_hits"],row[NEW+"_median_ms"]),("TIMEOUT",2,500))
        self.assertEqual(row[NEW+"_ms"],10000)
        groups = audit.repetitions(runs,{"a"},{"a","b"},list("abc"),{})
        hits = [r for r in groups if r["method"]==NEW]
        self.assertEqual([r["sometimes"] for r in hits],[0,0,1])
        self.assertEqual([r["always"] for r in hits],[1,2,2])
        with self.assertRaises(ValueError):
            audit.trace(self.info,runs[:2],["c"],{},self.data,{"c":"guard"})

    def test_old_and_new_verdicts_must_agree(self):
        old = deepcopy(self.data)
        old[MAIN]["a"] = outcome("VIOLATED")
        with self.assertRaises(ValueError):
            audit.trace(self.info,[self.data]*3,["a"],{},old,{"a":"neither"})

    def test_structural_groups_disjoint(self):
        meta = dict(relations=1,pc=0,int_slots=23,bool_slots=9)
        self.assertEqual(audit.eligibility(meta),"prefix")
        self.assertEqual(audit.eligibility(dict(meta,int_slots=22)),"neither")
        self.assertEqual(audit.eligibility(dict(meta,bool_slots=8)),"guard")
        self.assertEqual(audit.eligibility(dict(meta,bool_slots=1)),"neither")
        self.assertEqual(audit.eligibility(dict(meta,relations=2)),"neither")

    def test_eight_slot_protocol_and_sources(self):
        cfg = rel.protocol("repeat",METHODS[1:]+METHODS[:1],["a"])
        cfg.update(driver=stage.base.sha(Path(trials.__file__)),source=dict(audit.SOURCES),cpus=list(range(8)))
        audit.validate(cfg,["a"],1)
        for wrong in (dict(cfg,cpus=list(range(7))),dict(cfg,cpus=[0]*8),dict(cfg,limit_ms=9000)):
            with self.assertRaises(ValueError):
                audit.validate(wrong,["a"],1)
        cfg["source"][MAIN] = audit.SNAPSHOT
        with self.assertRaises(ValueError):
            audit.validate(cfg,["a"],1)

    def test_probe_prior_selection(self):
        info,*_ = rel.cohort()
        groups,_,_,old = history(info)
        eligibility = audit.cohorts(info)
        panel = probe.panel(info,old,groups,eligibility)
        self.assertEqual(len(set(panel)),8)
        self.assertTrue(groups["paced_gain"]|groups["paced_loss"]<=set(panel))
        self.assertEqual(set(eligibility.values()),{"prefix","guard","neither"})

    def test_balanced_order_and_disabled_switch(self):
        orders = [probe.order(i) for i in range(4)]
        self.assertTrue(all(set(pos)==set(METHODS) for pos in zip(*orders)))
        self.assertCountEqual([pair for order in orders for pair in zip(order,order[1:])],
                              list(permutations(METHODS,2)))
        rows = [dict(sha256="a",method=m,trial=i,cpu=2,events=[],status="PROVED",elapsed_ms=1)
                for i,order in enumerate(orders) for m in order]
        def check():
            return probe.summarize(rows,self.info,["a"],[2],self.data)
        self.assertEqual([r["hits"] for r in check()],[4]*4)
        rows[0]["cpu"] = 3
        with self.assertRaises(ValueError):
            check()
        rows[0]["cpu"] = 2
        rows[0]["events"] = [dict(name="guard",handoff=1)]
        with self.assertRaises(ValueError):
            check()
