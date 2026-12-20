import unittest
import z3

from evaluation.polynomial_suite import Case
from loopinv import sample_hull as sh
from loopinv.chc import parse_chc
from loopinv.ice import Budget, SearchStopped
from loopinv.locations import Graph


class InputHullTests(unittest.TestCase):
    def test_affine_projection(self):
        x, y, z = z3.Ints("n m a")
        frame = (x, y, z)
        for fact, expected in [
            (z3.And(y == x, z == 3*x-5), (x,)),
            (z3.Or(z3.And(x == 1, y == 1), z3.And(x == 4, y == 4)), (x, z)),
            (z3.And(x == 8, y == 4, z == 1), ()),
            (x > 3, frame), (z3.BoolVal(False), ()),
        ]:
            self.assertEqual(sh.input_axes(fact, frame, Budget(1500)), expected)
        with self.assertRaises(SearchStopped):
            sh.input_axes(x == y, frame, Budget(0))

    def test_shear_coverage(self):
        c = Case("odd", 1, 2, False)
        g = Graph(parse_chc(c.render().decode()).loop)
        stats = {}
        points, _ = sh.samples(g, Budget(3000), independent=True, stats=stats)
        self.assertEqual(stats["sample_dimensions"], {0: 1})
        self.assertIn((5, 5, 5, 10, 0), points[0])
        self.assertIn((5, 5, 0, 25, 25), points[1])

    def test_checked_solution(self):
        for bug in (False, True):
            p = parse_chc(Case("odd", 1, 2, bug).render().decode())
            result = sh.attempt(Graph(p.loop), Budget(4000), dict(queries=0), independent=True)
            if bug:
                self.assertIsNone(result)
            else:
                p.check_invariant(result[1])
