"""Check lifted spans, induction, potential signs and original-rule replay."""
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

import z3

from loopinv import quadratic_summary as qs,verify,locations
from loopinv.chc import parse_chc
from loopinv.ice import Budget,SearchStopped

TRIANGLES = """
(declare-fun A (Int Int) Bool)
(declare-fun B (Int Int) Bool)
(assert (A 0 0))
(assert (forall ((i Int)(s Int)) (=> (A i s) (A (+ i 1) (+ s i 1)))))
(assert (forall ((i Int)(s Int)) (=> (and (A i s) (> i 0)) (B i (+ s 1)))))
(assert (forall ((i Int)(s Int))
  (=> (and (B i s) (> s 0)) (B (- i 1) (+ (- s i) 1)))))
(assert (forall ((i Int)(s Int)) (=> (and (B i s) (>= i 0) (<= s 0)) false)))
"""


class QuadraticTests(TestCase):
    def setUp(self):
        self.x,self.y,self.z = z3.Ints("x y z")
        self.budget = Budget(5000)

    def test_linear_and_square_terms(self):
        h = qs.Hull((self.x,self.y))
        for i in range(4):
            h.join((i,i*i))
        self.assertIsNone(qs.sat_model(z3.And(h.formula,self.x*self.x!=self.y),self.budget))
        # The next point is dependent but weakens the sign x >= 0.
        h.join((-1,1))
        self.assertIsNotNone(qs.sat_model(z3.And(h.formula,self.x<0),self.budget))
        with self.assertRaises(SearchStopped):
            h.join((-1,1))

    def test_cross_terms(self):
        self.assertEqual(qs.lift((2,3),True),(1,2,3,4,9,6))
        h = qs.Hull((self.x,self.y,self.z),True)
        for a in range(-2,3):
            for b in range(-2,3):
                valid = z3.simplify(z3.substitute(h.formula,*zip(h.frame,map(z3.IntVal,(a,b,a*b)))))
                if not z3.is_true(valid):
                    h.join((a,b,a*b))
        self.assertIsNone(qs.sat_model(z3.And(h.formula,self.x*self.y!=self.z),self.budget))

    def test_value_difference_basis(self):
        graph = locations.Graph(parse_chc(TRIANGLES).loop)
        for i in graph.live:
            basis = qs.conserved(graph,i,self.budget)
            self.assertTrue(basis)
            for eq in basis:
                lhs = qs.expression(eq,qs.lift(graph.x))
                rhs = qs.expression(eq,qs.lift(graph.y))
                self.assertIsNone(qs.sat_model(z3.And(graph.edges[i,i],lhs!=rhs),self.budget))

    def test_inequality_and_original_edges(self):
        p = parse_chc(TRIANGLES)
        g = locations.Graph(p.loop)
        self.assertIsNone(qs.learn(g,self.budget,{}))
        stats = dict(queries=0)
        reason,text = qs.attempt(g,self.budget,stats)
        self.assertEqual(reason,qs.REASON)
        self.assertEqual(stats["quadratic_mode"],"potentials")
        p.check_invariant(text)
        self.assertGreater(stats["queries"],0)

    def test_unsafe_and_check_failure(self):
        q = parse_chc(TRIANGLES+"(assert (B 1 0))")
        self.assertIsNone(qs.attempt(locations.Graph(q.loop),self.budget,dict(queries=0)))
        answer = verify.solve(q.loop,verify.QUADRATIC,timeout_ms=3000)
        self.assertEqual(answer["status"],"VIOLATED")
        q.check_trace(answer["trace"])
        g = locations.Graph(parse_chc(TRIANGLES).loop)
        with patch.object(g,"certificate",side_effect=ValueError("rejected")):
            self.assertIsNone(qs.attempt(g,self.budget,dict(queries=0)))

    def test_reserve_and_size(self):
        g = SimpleNamespace(live={0:8},x=(self.x,)*8)
        for wall,reason in ((Budget(500),"time"),(self.budget,"size")):
            stats = dict(queries=0)
            self.assertIsNone(qs.attempt(g,wall,stats))
            self.assertIn(reason,stats["quadratic_stop"])

    def test_product_ablation(self):
        from evaluation.chc_quadratic import inspect,remove_products
        x,y,z = self.x,self.y,self.z
        candidate = z3.And(x*x==y,2*x==z,x*y<=3,y>=x-1)
        weaker,count = remove_products(candidate)
        self.assertEqual(count,2)
        self.assertIsNone(qs.sat_model(weaker!=z3.And(2*x==z,y>=x-1),self.budget))
        p = parse_chc(TRIANGLES)
        _,text = qs.attempt(locations.Graph(p.loop),self.budget,dict(queries=0))
        removed,status = inspect(TRIANGLES.encode(),text)
        self.assertGreater(removed,0)
        self.assertIn("violates",status)

    def test_reference_groups_and_mismatches(self):
        from evaluation.chc_quadratic import reference_table
        records = dict(a=dict(status="PROVED"), b=dict(status="VIOLATED"), c=dict(status="TIMEOUT"))
        info = {h:dict(group=i//2,label=label) for i,(h,label) in enumerate(
            (("a","sat_validated"),("b","unsat"),("c","sat")))}
        row = next(reference_table(info,{"test":records}))
        self.assertEqual((row["validated"],row["voted_safe"],row["violated"]),(1,0,1))
        self.assertEqual(row["group_rate"],50)
        records["a"]["status"] = "VIOLATED"
        with self.assertRaises(ValueError):
            next(reference_table(info,{"test":records}))
