"""References, relation-coordinate equivalence and paired evaluation integrity."""
from dataclasses import replace
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from loopinv.chc import parse_chc
from evaluation import polynomial_suite as gen, polynomial_eval as bench


class PolynomialTests(unittest.TestCase):
    def test_identity(self):
        cases = list(gen.cases())
        self.assertEqual(len(set(c.render() for c in cases)), 48)
        self.assertEqual(len(set(c.name for c in cases)), 48)
        self.assertEqual({c.plain for c in cases}, {c for c in cases if not c.shear})
        for c in cases:
            self.assertIn(replace(c, bug=not c.bug), cases)

    def test_signed_shears_and_witnesses(self):
        for f in gen.FAMILIES:
            for bug in (False, True):
                with self.subTest(family=f, bug=bug):
                    c = gen.Case(f, 2, -1, bug)
                    a = parse_chc(c.plain.render().decode())
                    b = parse_chc(c.render().decode())
                    gen.equivalence(a, b, c.shear)
                    proof = c.reference(b)
                    if bug:
                        b.check_trace(proof)
                        proof["states"][-1][-1] -= 1
                        with self.assertRaises(ValueError):
                            b.check_trace(proof)
                    else:
                        b.check_invariant(proof)

    def test_reject_perturbed_step(self):
        c = gen.Case("triangle", 1, 0, False)
        a = parse_chc(c.render().decode())
        b = parse_chc(replace(c, bug=True).render().decode())
        with self.assertRaises(ValueError):
            gen.equivalence(a, b, 0)
        with self.assertRaises(ValueError):
            b.check_invariant(c.reference(a))

    def test_wrong_shear(self):
        c = gen.Case("signed", 3, 1, False)
        with self.assertRaises(ValueError):
            gen.equivalence(parse_chc(c.plain.render().decode()), parse_chc(c.render().decode()), 2)

    def test_audit_evidence_and_completeness(self):
        case = next(gen.cases())
        inputs = {"key": (case, case.render())}
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root/"config.json").write_text(json.dumps(bench.protocol([0])))
            rows = [dict(method=m, order=i, cpu=0, elapsed_ms=10, cpu_ms=5, peak_kib=30,
                         sha256="key", status="UNKNOWN") for i, m in enumerate(bench.METHODS)]
            def audit(batch):
                (root/"runs.jsonl").write_text(batch)
                return bench.audit(root, inputs)
            text = json.dumps(rows)
            self.assertEqual(set(audit(text)), set(bench.METHODS))
            for bad in ("", text+"\n"+text, json.dumps(rows[::-1]), json.dumps(rows[:1])):
                with self.assertRaises(ValueError):
                    audit(bad)
            for change in (dict(status="VIOLATED"), dict(status="PROVED"),
                           dict(elapsed_ms=10001), dict(cpu=9)):
                with self.assertRaises(ValueError):
                    audit(json.dumps([dict(rows[0], **change), rows[1]]))
