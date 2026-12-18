"""Development-only gap, phase attribution and independent sample checks."""

from unittest import TestCase

from evaluation import chc_reserve_gap_report as report
from evaluation import chc_reserve_evidence as ev, chc_reserve_routes as routes


class GapTests(TestCase):
    def test_adaptive_rounds_are_not_the_fixed_limit(self):
        r = dict(status="TIMEOUT",location=dict(stop="no hypothesis",mask_rounds=289))
        self.assertEqual(report.classify(r),"stop")
        r["location"]["mask_rounds"] = 384
        self.assertEqual(report.classify(r),"rounds")

    def test_latest_stage_and_not_earlier_failure(self):
        row = dict(status="TIMEOUT", location=dict(stop="timeout",certificate_errors=["timeout"]))
        self.assertEqual(report.classify(row),"cert")
        row["pair"] = dict(stop="time budget exhausted")
        self.assertEqual(report.classify(row),"time")
        row["pair"].update(arithmetic=True,rejected=True,viable=True)
        self.assertEqual(report.classify(row),"choice")
        row["pair"]["viable"] = False
        self.assertEqual(report.classify(row),"conflict")
        row["status"] = "PROVED"
        self.assertEqual(report.classify(row),"proved")

    def test_local_relation_identity_survives_closure(self):
        block = dict(width=1,axes=[],constants=[],equalities=[],bounds=[])
        bank = dict(blocks={"0":block,"1":block},observations=[(None,(0,[0])),((1,[0]),None)])
        self.assertTrue(ev.local_fit(bank)["base"])
        bank["observations"].append(((0,[0]),(1,[0])))
        self.assertFalse(ev.local_fit(bank)["base"])

    def test_local_disjunction_is_in_current_language(self):
        bank = dict(blocks={"0":dict(width=1,axes=[[(0,1)],[(0,-1)]],constants=[-1,1],
                                      equalities=[],bounds=[])},
                    observations=[(None,(0,[-1])),(None,(0,[1])),((0,[0]),None)])
        self.assertTrue(ev.local_fit(bank)["base"])

    def test_lazy_ternary_masks_keep_locations_separate(self):
        columns = ev.Ternary({8},[({3},{6}),({12},{9})])
        self.assertEqual(set(columns),{8,2})
        self.assertEqual(set(columns),{8,2})

    def test_route_applicability(self):
        multi = dict(shape={"relations":2})
        single = dict(shape={"relations":1},pair={"contexts":{}})
        self.assertEqual([m for m in routes.MODES if routes.target(m,multi)],["mask_first","uncompressed"])
        self.assertEqual([m for m in routes.MODES if routes.target(m,single)],["direct","octagon"])

    def test_pair_repeats_always_include_control(self):
        probes = {"profile":{"x":dict(status="TIMEOUT")},"time":{"x":dict(status="PROVED")}}
        self.assertEqual(ev.schedule(probes),[("x","profile"),("x","time")])
        with self.assertRaisesRegex(ValueError,"incomplete"):
            ev.check_schedule(probes,ev.sources(8),[])

    def test_archive(self):
        report.archive(report.run.ARCHIVE)
