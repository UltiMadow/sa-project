"""Regression tests for caching confined to a single context certificate."""

import ast
from unittest import TestCase
from unittest.mock import patch

import z3

from loopinv import contexts, ranked, relational, verify
from loopinv.chc import parse_chc
from loopinv.ice import Budget, SearchStopped

PARITY = """
(declare-fun R (Bool Bool Int) Bool)
(assert (R true true 1))
(assert (R true false 0))
(assert (forall ((a Bool) (b Bool) (x Int))
  (=> (R a b x) (R (not a) (not b) x))))
(assert (forall ((a Bool) (b Bool) (x Int))
  (=> (and (R a b x) (= a b) (< x 1)) false)))
(assert (forall ((a Bool) (b Bool) (x Int))
  (=> (and (R a b x) (not (= a b)) (> x 0)) false)))
"""


class CertificateCacheTests(TestCase):
    def test_shared_subtrees_keep_printed_syntax(self):
        x,y = z3.Ints("x y")
        diff = x-y
        term = z3.Or(z3.And(diff<=2,y==0),z3.And(diff<=1,y==1))
        with patch.object(relational,"_build_syntax",wraps=relational._build_syntax) as build:
            plain = relational._syntax(term,{x,y})
            direct_calls = build.call_count
            build.reset_mock()
            cached = relational._syntax(term,{x,y},memoize=True)
            keys = [(c.args[0].get_id(),c.args[2]) for c in build.call_args_list]
        self.assertEqual(len(keys),len(set(keys)))
        self.assertLess(len(keys),direct_calls)
        self.assertEqual(ast.dump(cached),ast.dump(plain))
        self.assertEqual(ast.unparse(cached),ast.unparse(plain))

    def test_new_certificate_does_not_reuse_names_or_nodes(self):
        x,y = z3.Ints("x y")
        root = x+y<=7
        a = relational._syntax(root,{x,y},memoize=True)
        with self.assertRaises(ValueError):
            relational._syntax(root,{x},memoize=True)
        b = relational._syntax(root,{x,y},memoize=True)
        self.assertIsNot(a,b)
        self.assertIsNot(a.left,b.left)
        self.assertEqual(ast.unparse(a),ast.unparse(b))

    def test_operators_and_precedence(self):
        x,y = z3.Ints("x y")
        s = x+y
        term = z3.And(-(s*3)<s,x-s!=y,z3.Or(s>=x,z3.Not(s<=0)))
        a = relational._syntax(term,{x,y})
        b = relational._syntax(term,{x,y},memoize=True)
        self.assertEqual(ast.unparse(a),ast.unparse(b))

    def test_congruence_scope_is_preserved(self):
        x = z3.Int("x")
        root = z3.Or((x+1)%3==2,x+1<4)
        expected = relational._syntax(root,{x},congruences=True)
        got = relational._syntax(root,{x},congruences=True,memoize=True)
        self.assertEqual(ast.unparse(expected),ast.unparse(got))
        with self.assertRaises(ValueError):
            relational._syntax(root,{x},memoize=True)

    def test_cache_does_not_skip_reparse_or_three_internal_checks(self):
        p = parse_chc(PARITY)
        for on in (False,True):
            with (patch.object(ranked,"_syntax",wraps=relational._syntax) as syntax,
                  patch.object(ranked,"sat_model",wraps=ranked.sat_model) as checks):
                reason,text = contexts.refine(p.loop,(),Budget(3000),{},cache_certificate=on)
            self.assertEqual(syntax.call_args.kwargs["memoize"],on)
            self.assertEqual(checks.call_count,3)
            self.assertEqual(reason,contexts.REASON)
            p.check_invariant(text)

    def test_malformed_conversion_cannot_certify_a_candidate(self):
        p = parse_chc(PARITY)
        with patch.object(ranked,"_syntax",return_value=ast.Constant(True)):
            with self.assertRaises(SearchStopped):
                contexts.refine(p.loop,(),Budget(3000),{},cache_certificate=True)

    def test_cached_profile_preserves_concrete_violation(self):
        p = parse_chc("""
            (declare-fun R (Bool Bool Int) Bool)
            (assert (R false false 0))
            (assert (forall ((x Int)) (=> (R false false x) (R true true (+ x 1)))))
            (assert (=> (R true true 1) false))""")
        result = verify.solve(p.loop,verify.CACHED,timeout_ms=3000)
        self.assertEqual(result["status"],"VIOLATED")
        p.check_trace(result["trace"])

    def test_only_new_method_opts_into_context_cache(self):
        p = parse_chc(PARITY)
        from loopinv import disjunctions
        original = verify._live_search

        def unfinished(*args):
            # Force the same live prefix into the pair-search dispatch.
            first,retried = original(*args)
            first.status = "UNKNOWN"
            return first,retried

        for method in (verify.CACHED,verify.ELASTIC):
            with (patch.object(verify,"_live_search",side_effect=unfinished),
                  patch.object(disjunctions,"attempt",wraps=disjunctions.attempt) as pair):
                verify.solve(p.loop,method,timeout_ms=3000)
            self.assertTrue(pair.call_args.kwargs["extend"])
            self.assertEqual(pair.call_args.kwargs["cache_certificate"],method==verify.CACHED)
