"""Shared local terms must survive export and both levels of Horn validation."""

import json
from pathlib import Path
from unittest import TestCase
from unittest.mock import patch

import z3

from loopinv import locations, relation_model as model, verify
from loopinv.chc import parse_chc
from loopinv.ice import Budget, SearchStopped


PROGRAM = """
(declare-fun A (Int Bool) Bool)
(declare-fun B (Int) Bool)
(assert (A 0 false))
(assert (forall ((x Int) (flag Bool)) (=> (A x flag) (B x))))
(assert (forall ((x Int)) (=> (and (B x) (not (= x 0))) false)))
"""


def pack(*terms):
    return model.PREFIX + json.dumps(terms)


class RelationModelTests(TestCase):
    def setUp(self):
        self.program = parse_chc(PROGRAM)
        self.graph = locations.Graph(self.program.loop)
        self.slots = self.graph.x

    def test_equivalence_mod_let_and_padding(self):
        proof = pack("(and (= x0 0) (= (>= x0 1) (= x1 1)))",
                     "(let ((a!1 (mod (+ x0 x1) 2))) (and (= x0 0) (<= a!1 0)))")
        self.program.check_invariant(proof)

    def test_each_original_obligation_rejects_a_bad_model(self):
        for kind,terms in (("init",("false","false")),("step",("true","false")),
                           ("bad",("true","true"))):
            with self.subTest(kind=kind),self.assertRaisesRegex(ValueError,kind):
                self.program.check_invariant(pack(*terms))

    def test_serialized_candidate_rechecked_on_uncompressed_graph(self):
        g = self.graph
        g.compress(Budget(2000))
        with patch.object(model,"encode",return_value=pack("false","false")):
            with self.assertRaisesRegex(SearchStopped,"rejected"):
                g.certificate({},Budget(2000),relation_model=True)

    def test_tree_limit_is_avoided_by_sharing(self):
        x,b = self.slots
        term = z3.And(x==0,(x>=1)==(b==1))
        for _ in range(14):
            term = z3.And(term,term)
        proof = self.graph.certificate({0:term,1:x==0},Budget(3000),relation_model=True)
        self.assertIn("let",proof)
        self.assertLess(len(proof),5000)
        self.program.check_invariant(proof)

    def test_forbid_commands_before_calling_smt_parser(self):
        for t in ("true) (assert false", "false (check-sat)", "(include \"a\")",
                  "true ; ignored", "(declare-const x Int)", "(= pc 0)", "(forall ((x0 Int)) true)"):
            with self.subTest(t=t),patch.object(z3,"parse_smt2_string") as parser:
                with self.assertRaises(ValueError):
                    model.decode(pack(t,"true"),self.slots,2,Budget(1000))
                parser.assert_not_called()

    def test_malformed_or_incomplete_models(self):
        for text in (pack("true"),pack(False,"true"),pack("","true"),pack("0","true"),
                     pack("true","true","false"),pack("(= x9 0)","true"),pack("(= (mod x0 0) 0)","true"),
                     pack("(<= (div x0 x1) 0)","true"),model.PREFIX+"["):
            with self.subTest(text=text),self.assertRaises(ValueError):
                self.program.check_invariant(text)
        with self.assertRaises(ValueError):
            model.encode({0:z3.BoolVal(True)},2,Budget(1000))

    def test_expiry_and_size_limits_fail_closed(self):
        with self.assertRaises(SearchStopped):
            model.decode(pack("true","true"),self.slots,2,Budget(0))
        with patch.object(model,"MAX_LENGTH",1),self.assertRaises(ValueError):
            model.encode({0:z3.BoolVal(True),1:z3.BoolVal(True)},2,Budget(1000))

    def test_original_text_and_new_certificate_are_both_accepted(self):
        for enabled in (False,True):
            result,stats = locations.attempt(self.program.loop,True,Budget(5000),
                                             stable=True,protected=True,relation_model=enabled)
            self.assertEqual(stats["stop"],"proved")
            self.assertEqual(result[1].startswith(model.PREFIX),enabled)
            self.program.check_invariant(result[1])

    def test_relay_example_rejects_a_missing_flag_flip(self):
        source = (Path(__file__).resolve().parents[1]/"examples/relation_flag.smt2").read_text()
        program = parse_chc(source)
        result,stats = locations.attempt(program.loop,True,Budget(5000),stable=True,
                                         protected=True,relation_model=True)
        self.assertEqual(stats["stop"],"proved")
        self.assertTrue(result[1].startswith(model.PREFIX))
        program.check_invariant(result[1])
        changed = parse_chc(source.replace("(Relay x y z (not b))","(Relay x y z b)"))
        with self.assertRaisesRegex(ValueError,"step"):
            changed.check_invariant(result[1])

    def test_real_error_still_has_a_trace(self):
        p = parse_chc(PROGRAM.replace("(A 0 false)","(A 1 true)"))
        answer = verify.solve(p.loop,"relation-cert",timeout_ms=3000)
        self.assertEqual(answer["status"],"VIOLATED")
        p.check_trace(answer["trace"])
