"""Regression tests for development-only gap measurement and finite ICE evidence."""

import unittest
from types import SimpleNamespace

from evaluation import chc_stable_choices as choices, chc_stable_evidence as ev
from evaluation import chc_stable_gap_report as report, chc_stable_samples as samples
from evaluation.chc_native_gap import select_gap
from evaluation.chc_stable_routes import local_partners
from loopinv.ice import Budget


class StableGapTests(unittest.TestCase):
    def test_gap_union_excludes_existing_proofs(self):
        p, t, v = (dict(status=s) for s in ("PROVED", "TIMEOUT", "VIOLATED"))
        data = {h: dict(spacer=x, golem=y) for h,x,y in (
            ("a", p,p), ("b",p,t), ("c",t,p), ("d",p,p), ("e",t,t))}
        main = dict(a=t,b=t,c=t,d=p,e=t)
        self.assertEqual(select_gap(main,data),dict(a="spacer+golem", b="spacer", c="golem"))
        with self.assertRaises(ValueError):
            select_gap(dict(main, a=v),data)
        with self.assertRaises(ValueError):
            select_gap(dict(main, f=t),data)

    def test_final_stage_and_incomplete_selection(self):
        loc = dict(stop="no hypothesis", mask_rounds=192, rejected=False)
        self.assertEqual(samples.cause(dict(location=loc)), "rounds")
        q = dict(arithmetic=True, rejected=True, viable=True, stop="no hypothesis or round limit")
        row = dict(location=loc,pair=q)
        self.assertEqual(samples.cause(row), "greedy")
        self.assertEqual(ev.targets("trim", {"x":row}), {"x"})
        q["viable"] = False
        self.assertEqual(samples.cause(row), "conflict")
        q.update(arithmetic=False,stop="time budget exhausted")
        self.assertEqual(samples.cause(row), "time")

    def test_location_order_and_disjoint_columns(self):
        bank = SimpleNamespace(constants=[-1,0,1])
        blocks = {3:(0,7,[False],bank), 0:(7,7,[False],bank)}
        self.assertEqual(local_partners(blocks,0),0)
        self.assertEqual(local_partners(blocks,2),0b1110000)
        self.assertEqual(local_partners(blocks,3),0b1110000)
        self.assertEqual(local_partners(blocks,5),0)
        self.assertEqual(local_partners(blocks,9),0b1110000 << 7)
        with self.assertRaises(ValueError):
            local_partners(blocks,14)

    def test_trim_preserves_necessary_implication_source(self):
        bank = SimpleNamespace(positives=[0], negatives=[1], edges=[(2,1)])
        terms = [(-1,0),(-1,1),(-1,2)]
        self.assertEqual(choices.trim(bank, terms, Budget(500)), terms[:2])
        with self.assertRaises(ValueError):
            choices.trim(bank, terms[:1], Budget(500))
        self.assertFalse(choices.rejected((0,1), 1))
        self.assertTrue(choices.rejected((0,1), 3))

    def test_separation_on_nonconvex_location(self):
        # Accept both ends and reject their midpoint.
        block = dict(width=1, axes=[[(0,1)], [(0,-1)]], constants=[-2,0], equalities=[], bounds=[])
        bank = dict(blocks={"0":block},observations=[
            (None,(0,[0])), (None,(0,[2])), ((0,[1]),None)])
        fit = samples.local_fit(bank)
        self.assertTrue(fit["or"])
        self.assertTrue(fit["mod"])
        self.assertFalse(fit["convex"])
        self.assertFalse(fit["cuts"])

    def test_position_index_is_part_of_sample(self):
        b = dict(width=1,axes=[[(0,1)]],constants=[0],equalities=[],bounds=[])
        # An already consistent location bank must not be called a conflict.
        with self.assertRaisesRegex(ValueError,"reproduce"):
            samples.local_fit(dict(blocks={"0":b,"1":b},
                                   observations=[(None,(0,[0])), ((1,[0]),None)]))

    def test_repetition_schedule_and_validation(self):
        p = dict(status="PROVED", elapsed_ms=50, certificate="True")
        rows = {"profile":{"h":dict(status="TIMEOUT")},"time":{"h":p},"both":{"h":p}}
        self.assertEqual(ev.schedule(rows), [("h","both"), ("h","profile"), ("h","time")])
        with self.assertRaises(ValueError):
            report.check_trials(rows,[])
        for row in (dict(status="PROVED"),dict(status="VIOLATED"),dict(status="TIMEOUT",elapsed_ms=20)):
            with self.assertRaises(ValueError):
                ev.validate(row)

    def test_archive(self):
        report.audit(report.run.ARCHIVE)
