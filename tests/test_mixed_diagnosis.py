"""Small falsifiable examples for the early-hull development gap diagnosis."""
from unittest import TestCase

import z3

from evaluation.mixed_evidence import equivalent
from evaluation.mixed_forms import coefficients, profile
from evaluation.mixed_ladder import expand
from evaluation.mixed_records import index
from evaluation.mixed_report import classify, summarize
from evaluation.hull_release import ROOT
from evaluation.mixed_signatures import check, search
from evaluation.mixed_witness import forced
from loopinv.chc import parse_chc
from loopinv.ice import Budget
from loopinv.zone_refinement import Partitioned
from tests.test_chc_paths import SAFE, P, Q, X, Y, BAD


class MixedDiagnosisTests(TestCase):
    def setUp(self):
        self.loop = parse_chc(SAFE).loop
        self.bank = Partitioned(self.loop, (0,1), {})

    def test_mandatory_join_is_not_an_executable_trace(self):
        steps = [(Y,BAD), (X,Y)]
        for lang in ("fixed", "full", "exact", "octagon", "convex"):
            self.assertTrue(forced(self.bank, [P,Q], steps, [BAD], lang, Budget(1500)))
            self.assertFalse(forced(self.bank, [P], steps, [BAD], lang, Budget(1500)))
        self.assertFalse(forced(self.bank, [P,Q], steps, [BAD], "atoms", Budget(1500)))

    def test_bridge_replays_and_rejects_fabricated_edges(self):
        self.bank.cuts = [0]
        path = [Q,X,Y,Y,BAD,BAD]
        self.assertEqual(check(self.loop, self.bank, (0,1), path), 1)
        result = search(self.loop, self.bank, (0,1), depth=2)
        self.assertEqual((result["stop"], result["depth"]), ("obstruction",2))
        with self.assertRaisesRegex(ValueError, "concrete edge"):
            check(self.loop, self.bank, (0,1), [Q,X,BAD,BAD])
        with self.assertRaisesRegex(ValueError, "distinguishable"):
            check(self.loop, self.bank, (0,1), [P,X,Y,Y,BAD,BAD])
        with self.assertRaisesRegex(ValueError, "frames"):
            check(self.loop, self.bank, (0,1), [Q,X,Y])
        with self.assertRaisesRegex(ValueError, "not a fact"):
            check(self.loop, self.bank, (0,1), [X,X,Y,Y,BAD,BAD])
        with self.assertRaisesRegex(ValueError, "distinguishable"):
            check(self.loop, self.bank, (0,1,2), path)

    def test_negative_depth_is_inconclusive(self):
        self.assertEqual(search(self.loop, self.bank, (0,1), depth=2)["stop"], "depth limit")

    def test_semantic_model_checks(self):
        a,b = z3.Bools("a b")
        x = z3.Int("x")
        def fits(body, bits=(0,1)):
            return equivalent(self.bank, [a,b,x], [(body,set())], bits, Budget(2000))
        self.assertEqual(fits(z3.Or(b, x<=0)), "fits")
        self.assertEqual(fits(z3.Or(b, x<=0), (0,)), "different")
        self.assertEqual(fits(x>90), "different")
        self.assertEqual(fits(z3.Or(x>90, x<=90)), "fits")
        expand(self.bank, [])
        self.assertEqual(fits(x<=0), "different")

    def test_direction_normalization_and_nonlinear_rejection(self):
        x,y,z = z3.Ints("x y z")
        slots = {v.get_id():i for i,v in enumerate([x,y,z])}
        self.assertEqual(coefficients(4*x-2*y+8,slots), ((0,2),(1,-1)))
        self.assertIsNone(coefficients(x*y,slots))
        out = profile([x,y,z], [(z3.And(x+y>2, 2*x-y==z), set())])
        self.assertEqual((out["kind"],out["max_coeff"],out["unparsed"]), (3,2,0))

    def test_overlap_priority_and_contradictions(self):
        self.assertEqual(classify("fixed",True,False,False,False,False,False),0)
        self.assertEqual(classify("",True,False,False,False,False,True),1)
        self.assertEqual(classify("",False,True,False,True,False,True),3)
        self.assertEqual(classify("",False,False,False,False,False,True),6)
        with self.assertRaises(ValueError):
            classify("",True,False,False,True,False,True)
        with self.assertRaises(ValueError):
            classify("",False,False,False,False,False,False)

    def test_reject_foreign_and_duplicate_cases(self):
        for keys in (["a","a"], ["a","c"], ["a"]):
            with self.assertRaises(ValueError):
                index([dict(sha256=h) for h in keys], ["a","b"])

    def test_archived_development_diagnosis(self):
        rows = summarize(ROOT/"mixed-profile")
        self.assertEqual(len(rows), 71)
        self.assertTrue(all(r["original"]=="TIMEOUT" for r in rows))
        focus = [r for r in rows if r["external_count"]]
        self.assertEqual((len(focus),sum(r["external_count"] for r in focus)),(30,112))
        self.assertEqual(sum(r["full_depth"]!="" for r in rows),24)
        self.assertEqual(sum(r["strict_depth"]!="" for r in rows),10)
        self.assertEqual(sum(bool(r["arm"]) for r in rows),11)
        self.assertEqual(sum(r["wins"] for r in rows),9)
