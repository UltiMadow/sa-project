import unittest

import z3

from loopinv.ice import Budget
from loopinv.rank_samples import basis
from loopinv.sample_hull import fit


class RankTests(unittest.TestCase):
    def test_redundant_large_samples(self):
        rows = [(k, 9*k+7, k*k) for k in range(2**63, 2**63+20)]
        for mode in (True, False):
            self.assertEqual(len(basis(rows, 3, mode)), 5 if mode else 4)
            self.assertEqual(len(basis(rows[::-1], 3, mode)), 5 if mode else 4)

    def test_sign_of_redundant_point(self):
        x, = z3.Ints("x")
        rows = [(0,), (1,), (2,), (-1,)]
        self.assertEqual(len(basis(rows, 1, True)), 3)
        term = fit((x,), rows, True, Budget(2000), ranked=True)
        self.assertTrue(z3.is_true(z3.simplify(term)))

    def test_preserve_polynomial_space(self):
        frame = z3.Ints("x y z w")
        rows = [(i, j, i*j, 2*i+1) for i in range(-3, 4) for j in range(-3, 4)]
        for mode in (True, False):
            b = Budget(3000)
            before = fit(frame, rows, mode, b)
            stats = {}
            after = fit(frame, rows, mode, b, ranked=True, stats=stats)
            self.assertEqual(before.sexpr(), after.sexpr())
            self.assertLess(stats["fit_kept"], len(rows))
