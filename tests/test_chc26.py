import tempfile
import unittest
from collections import Counter
from pathlib import Path
from unittest.mock import patch

from evaluation import chc26 as catalog, chc26_source as source
from evaluation.chc26_history import lookup, previous_rules, relation_key
from evaluation.chc26_structure import summarize

LOOP = """
(set-logic HORN)
(declare-fun |R| (Int) Bool)
(assert (forall ((a Int)) (=> (= a 0) (R a))))
(assert (forall ((a Int)(b Int)) (=> (and (R a) (< a 10) (= b (+ a 1))) (R b))))
(assert (forall ((a Int)) (=> (and (R a) (> a 10)) false)))
(check-sat)
"""


class StaticTests(unittest.TestCase):
    def test_labels_are_not_used(self):
        for verdict in ("false", "true", "unknown"):
            meta = f"input_files: data.smt2\nexpected_verdict: {verdict}\n".encode()
            self.assertEqual(source.source("dir/file.yml", meta), "dir/data.smt2")
        with self.assertRaises(ValueError):
            source.source("dir/file.yml", b"input_files: ../data.smt2")
        with self.assertRaises(ValueError):
            source.tasks(b"./x.yml\n")

    def test_alpha_and_let_dedup(self):
        original, _ = summarize(LOOP)
        other = LOOP.replace("(= b (+ a 1))", "(let ((x (+ 1 a))) (= x b))")
        other = other.replace("R", "Relation").replace("(a Int)", "(z Int)").replace(" a ", " z ")
        other = other.replace(" a)", " z)")
        self.assertEqual(summarize(other)[0]["normalized"], original["normalized"])
        self.assertEqual(original["tier"], "A")
        for text in (LOOP.replace("> a 10", "> a 11"), LOOP.replace("+ a 1", "+ a 2")):
            stats, _ = summarize(text)
            self.assertNotEqual(stats["normalized"], original["normalized"])
            self.assertEqual(stats["template"], original["template"])

    def test_only_trivial_sinks_fold(self):
        text = LOOP.replace("(assert", "(declare-fun fail () Bool)\n(assert", 1)
        text = text.replace("false", "fail").replace("(check-sat)", "(assert (=> fail false))")
        folded, _ = summarize(text)
        self.assertEqual(folded["normalized"], summarize(LOOP)[0]["normalized"])
        self.assertEqual((folded["predicates"], folded["relations"]), (2, 1))
        more = text.replace("(=> fail false)", "(=> (and fail (= 1 2)) false)")
        self.assertEqual(summarize(more)[0]["error_sink"], 0)

    def test_parallel_dependency_and_unconstrained_update(self):
        text = """
        (declare-fun R (Int Int) Bool)
        (assert (forall ((a Int)(b Int)) (R a b)))
        (assert (forall ((a Int)(b Int)(c Int)(d Int))
          (=> (and (R a b) (= d (+ 1 c)) (= c (+ 1 a))) (R c d))))
        (assert (forall ((a Int)(b Int)) (=> (R a b) false)))
        """
        self.assertEqual(summarize(text)[0]["reason"], "substitution")
        cyclic = text.replace("(= c (+ 1 a))", "(= c (+ 1 d))")
        self.assertEqual(summarize(cyclic)[0]["reason"], "relational_updates")
        incomplete = text.replace("(= d (+ 1 c))", "true")
        self.assertEqual(summarize(incomplete)[0]["tier"], "C")
        extended, _ = summarize(LOOP.replace("(+ a 1)", "(mod (+ a 1) 7)"))
        self.assertEqual((extended["tier"], extended["mod"]), ("B", 1))

    def test_boolean_and_acyclic_and_nonlinear(self):
        text = """(declare-fun R (Bool) Bool)
        (assert (forall ((x Bool)) (R x)))
        (assert (forall ((x Bool)) (=> (R x) (R x))))
        (assert (forall ((x Bool)) (=> (and (R x) x) false)))"""
        self.assertEqual(summarize(text)[0]["reason"], "boolean_state")
        self.assertEqual(summarize(text.replace("(=> (R x) (R x))", "(R x)"))[0]["tier"], "D")
        with self.assertRaisesRegex(ValueError, "nonlinear"):
            summarize(LOOP.replace("(R a) (<", "(R a) (R b) (<"))

    def test_history_key_uses_the_bad_condition(self):
        spec = dict(variables=["i"], pre="i == 0", guard="i < 10", exit="True",
                    branches=[dict(updates={"i": "i+1"})], post="i <= 10")
        key = relation_key(list(previous_rules(spec)), 1)
        stat, rules = summarize(LOOP)
        self.assertEqual(lookup(rules, stat, {key: "old"}), ("old", True))
        stat, rules = summarize(LOOP.replace("> a 10", "> a 9"))
        self.assertEqual(lookup(rules, stat, {key: "old"}), ("", True))


class PartitionTests(unittest.TestCase):
    def test_related_variants(self):
        for a, b in (("aeval-unsafe/s_split_05_000_001.yml",
                      "aeval-benchmarks/multi-phase/s_split_05_000_000.yml"),
                     ("vmt-chc-benchmarks/lustre/DRAGON_all_e2_234_000.yml",
                      "vmt-chc-benchmarks/lustre/DRAGON_1_000.yml"),
                     ("hcai-bench/svcomp/O0/O0_foo_true-unreach-call_000.yml",
                      "hcai-bench/svcomp/O3/O3_foo_false-unreach-call_001.yml")):
            self.assertEqual(catalog.family(a), catalog.family(b))

    def test_transitive_contamination(self):
        rows = [dict(task=f"test/{name}_000.yml", sha256=str(i), normalized=str(i),
                     template=key, history_match=exposure) for i, (name, key, exposure) in enumerate(
                     [("code1", "a", "prior"), ("code2", "b", ""), ("other", "b", "")])]
        catalog.partition(rows)
        self.assertEqual({r["split"] for r in rows}, {"prior"})

    def test_coverage_and_frozen_partitions(self):
        info = catalog.verify_archive(source.ARCHIVE)
        self.assertEqual((info["raw"]["inputs"], info["exact_unique"], info["unique"]["inputs"]),
                         (1406, 1289, 1268))
        rows = catalog.read_rows(source.ARCHIVE)
        self.assertEqual(Counter(r["split"] for r in rows if not r["duplicate_of"]),
                         dict(prior=117, dev=805, holdout=346))
        self.assertEqual(sum(r["exposure"] == "aeval-source" for r in rows), 108)
        self.assertTrue(all(r["split"] == "prior" for r in rows if r["exposure"]))
        next(r for r in rows if r["split"] == "holdout")["split"] = "dev"
        with self.assertRaises(ValueError):
            catalog.validate(rows)

    def test_dev_reader_only_requests_selected_programs(self):
        with patch.object(source, "read_inputs", return_value=[]) as reader:
            self.assertEqual(list(catalog.load_dev()), [])
        paths = reader.call_args.args[1]
        self.assertEqual(len(paths), 805)
        excluded = {r["input"] for r in catalog.read_rows(source.ARCHIVE) if r["split"] != "dev"}
        self.assertTrue(excluded.isdisjoint(paths))

    def test_tampered_archive(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for name in ("manifest.json", "inventory.csv", "RESULTS.md", "dev.set", "holdout.set", "prior.set"):
                (root/name).write_bytes((source.ARCHIVE/name).read_bytes())
            (root/"holdout.set").write_text("")
            with self.assertRaisesRegex(ValueError, "archive mismatch"):
                catalog.verify_archive(root)
