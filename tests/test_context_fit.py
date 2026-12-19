from unittest import TestCase
import z3

from loopinv import separators
from loopinv.chc import parse_chc
from loopinv.ice import Budget
from loopinv.contexts import Regions
from tests.test_chc_paths import SAFE, P,Q,X


class SeparatorTests(TestCase):
    def setUp(self):
        self.loop = parse_chc(SAFE).loop
        self.bank = Regions(self.loop, ())

    def test_pair_has_correct_concrete_and_symbolic_meaning(self):
        options = list(separators.pairs(self.bank,[P,Q,P],X,Budget(500)))
        self.assertEqual(len(options),1)
        c = options[0]
        for point in [P,Q,X,(0,0,-10)]:
            self.assertEqual(c.holds(point),point!=X)
            expr = z3.substitute(c.encode(self.loop.state),*zip(self.loop.state,map(z3.IntVal,point)))
            self.assertEqual(z3.is_true(z3.simplify(expr)),c.holds(point))

    def test_degenerate_and_cross_context(self):
        for points in ([],[X],[P,Q,X]):
            self.assertFalse(list(separators.pairs(self.bank,points,X,Budget(500))))
        with self.assertRaises(ValueError):
            list(separators.pairs(self.bank,[(1,1,0)],X,Budget(500)))
