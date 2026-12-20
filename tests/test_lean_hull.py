import unittest
import z3

from loopinv import sample_hull as sh
from loopinv.locations import Graph, violation
from loopinv.ice import Budget
from loopinv.chc import parse_chc
from evaluation.polynomial_suite import Case


class LeanTests(unittest.TestCase):
    def test_redundant_signs(self):
        frame = z3.Ints("a b c d e")
        points = [(k, k, -4, k*k, 0) for k in range(8)]
        stats = {}
        a, b = (sh.fit(frame, points, True, Budget(1500), ranked=True, lean=flag, stats=stats)
                for flag in (False, True))
        self.assertEqual(stats["omitted_signs"], 3)
        solver = z3.Solver()
        solver.add(a != b)
        self.assertEqual(solver.check(), z3.unsat)

    def test_goal_still_checked(self):
        p = parse_chc(Case("odd", 1, 2, True).render().decode())
        graph = Graph(p.loop)
        top = {i: z3.BoolVal(True) for i in graph.live}
        self.assertIsNone(violation(graph, top, Budget(1500), goals=False))
        self.assertIsNotNone(violation(graph, top, Budget(1500), only_goals=True))
        self.assertIsNone(sh.attempt(graph, Budget(4000), dict(queries=0), profile="lean-hull"))

    def test_fewer_checks(self):
        p = parse_chc(Case("odd", 1, 2, False).render().decode())
        counts = []
        for m in ("rank-hull", "lean-hull"):
            stats = dict(queries=0)
            proof = sh.attempt(Graph(p.loop), Budget(4000), stats, profile=m)
            p.check_invariant(proof[1])
            counts.append(stats["queries"])
        self.assertLess(counts[1], counts[0])
