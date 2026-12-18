"""Frozen controls, a priori targets, and independent validation of relation proofs."""

import csv
import json
from unittest import TestCase

from evaluation import chc_relation_cert as run, chc_relation_cert_report as report
from evaluation.chc_relation_cert_export import compare
from evaluation.chc_relation_cert import E, A, PREFIX


class RelationStudyTests(TestCase):
    def test_rotate_paired_order(self):
        jobs = list(run.schedule([(i,b"") for i in range(3)]))
        self.assertEqual([(i,m) for i,_,m in jobs],
                         [(0,E),(0,A),(1,A),(1,E),(2,E),(2,A)])

    def test_select_historical_drift_and_add_frozen_targets_once(self):
        timeout,proof,error = (dict(status=s) for s in ("TIMEOUT","PROVED","VIOLATED"))
        data = {m:dict(gain=timeout,loss=proof,miss=error,same=proof,target=timeout)
                for m in report.ALL}
        data[A].update(gain=proof,loss=timeout)
        data[report.HIST]["miss"] = timeout
        ids = report.selected(data,{"gain","target"})
        self.assertEqual(ids,{"target","gain","loss","miss"})
        jobs = list(report.schedule(ids))
        self.assertEqual(len(jobs),len(set(jobs)))
        self.assertEqual(len(jobs),2*len(ids)*report.TRIALS)
        with self.assertRaisesRegex(ValueError,"incomplete"):
            report.validate((None,None,data,{"target"},None,{},{}),[])

    def test_targets_from_original_candidate_validation(self):
        evidence = json.loads((report.gap.ARCHIVE/"certificates.json").read_text())
        parent = {r["sha256"]:dict(status="TIMEOUT") for r in evidence["rows"]}
        fixed = report.targets(parent)
        self.assertEqual(len(fixed),5)
        self.assertEqual(sum(evidence["checks"][h].count("valid") for h in fixed),6)
        parent[next(iter(fixed))]["status"] = "PROVED"
        with self.assertRaisesRegex(ValueError,"targets"):
            report.targets(parent)

    def test_new_format_only_for_location_proofs(self):
        row = dict(status="PROVED",method=A,phase="location",certificate=PREFIX+'["true","false"]')
        report.validate_row(row)
        for change in (dict(phase="pairs"),dict(status="VIOLATED"),dict(method=E),
                       dict(certificate=PREFIX+"[]"),dict(certificate=PREFIX+'["true",true]')):
            with self.assertRaises(ValueError):
                report.validate_row(dict(row,**change))

    def test_export_control_distinguishes_boolean_equality(self):
        import loopinv.chc, loopinv.ice, loopinv.locations
        raw = b"""
        (declare-fun A (Int) Bool)
        (declare-fun B (Int) Bool)
        (assert (A 0))
        (assert (forall ((x Int)) (=> (A x) (B x))))
        (assert (forall ((x Int)) (=> (and (B x) (< x 0)) false)))
        """
        plain = PREFIX + json.dumps(["(= x0 0)", "(= x0 0)"])
        equiv = PREFIX + json.dumps(["(= x0 0)", "(= (>= x0 0) (<= x0 0))"])
        loopinv.chc.parse_chc(raw.decode()).check_invariant(equiv)
        self.assertEqual(compare(raw, plain, loopinv)[0], "valid")
        self.assertEqual(compare(raw, equiv, loopinv), ("no affine syntax for this SMT term", "=", ""))

    def test_identical_model_export_findings(self):
        with (run.ARCHIVE/"comparison.csv").open() as f:
            models = {r["sha256"]:r for r in csv.DictReader(f) if r["relation_model"]=="1"}
        with (run.ARCHIVE/"export.csv").open() as f:
            results = list(csv.DictReader(f))
        self.assertCountEqual([r["sha256"] for r in results], list(models))
        for r in results:
            identity = models[r["sha256"]]
            self.assertEqual((r["input"],r["target"]), (identity["input"],identity["target"]))
            self.assertEqual(r["old_export"]=="valid", r["target"]=="0")
            self.assertEqual(bool(r["old_chars"]), r["old_export"]=="valid")

    def test_both_methods_archived(self):
        report.audit(run.ARCHIVE)
