import unittest
from types import SimpleNamespace

from evaluation.polynomial_suite import Case
from loopinv import locations, verify
from loopinv.chc import parse_chc
from loopinv.sample_hull import REASON


class EarlyHullTests(unittest.TestCase):
    def test_reserves(self):
        g = SimpleNamespace(x=range(5), live=range(2))
        stats = {"translation_stop": "nonuniform intermediate step"}
        for ms, expected in [(0, 0), (2200, 0), (3400, 800), (9000, 1500)]:
            self.assertEqual(locations.hull_window(g, stats, ms), expected)
        self.assertEqual(locations.hull_window(g, {}, 9000), 0)
        g.x = range(6)
        self.assertEqual(locations.hull_window(g, stats, 9000), 0)

    def test_dispatch(self):
        for bug in (False, True):
            p = parse_chc(Case("odd", 2, -1, bug).render().decode())
            result = verify.solve(p.loop, verify.EARLY_HULL, timeout_ms=10000)
            if bug:
                self.assertEqual(result["status"], "VIOLATED")
                p.check_trace(result["trace"])
            else:
                self.assertEqual(result["reason"], REASON)
                self.assertGreaterEqual(result["location_stats"]["sample_early_ms"], 500)
                p.check_invariant(result["invariant"])
