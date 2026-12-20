from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
import json
import unittest

from evaluation.hull_ablation import effect
from evaluation import hull_release as study
from evaluation import hull_trials as trial


class ReleaseTests(unittest.TestCase):
    def setUp(self):
        self.info = {"a": dict(input="a", shape="integer", label="sat"),
                     "b": dict(input="b", shape="multi", label="unsat")}
        self.data = {m: {"a": dict(status="PROVED", elapsed_ms=200),
                         "b": dict(status="VIOLATED", elapsed_ms=250)}
                     for m in study.METHODS}

    def test_differences_include_loss_and_ties(self):
        self.assertEqual(study.changed(self.data), set())
        self.data[study.EARLY]["a"].update(status="TIMEOUT", elapsed_ms=10000)
        self.data[study.MAIN]["b"].update(status="UNKNOWN", elapsed_ms=700)
        self.assertEqual(study.changed(self.data), {"a", "b"})
        rows = list(study.ablation(self.info, self.data))
        x = next(r for r in rows if r["before"] == study.MAIN and
                 r["after"] == study.EARLY and r["shape"] == "all")
        self.assertEqual((x["proof_loss"], x["error_gain"], x["common"]), (1, 1, 0))
        self.assertAlmostEqual(x["saved_s"], -9.35)
        self.data[study.BASE].pop("a")
        with self.assertRaises(ValueError):
            study.changed(self.data)

    def test_common_time_excludes_timeout_gains(self):
        self.data[study.MAIN]["a"].update(status="TIMEOUT", elapsed_ms=10000)
        self.data[study.MAIN]["b"]["elapsed_ms"] = 240
        row = effect("paired", self.data, study.MAIN, study.EARLY)
        self.assertEqual((row["shared"], row["gain"], row["loss"]), (1, 1, 0))
        self.assertEqual(row["shared_saved_s"], -0.01)
        self.data[study.EARLY]["b"]["status"] = "PROVED"
        with self.assertRaises(ValueError):
            effect("paired", self.data, study.MAIN, study.EARLY)

    def test_repeats_do_not_overwrite(self):
        d = deepcopy(self.data)
        d[study.EARLY]["a"].update(status="TIMEOUT", elapsed_ms=10000)
        rows, totals = study.stability(self.info, [self.data, d, d], ["a", "b"], {"a"}, {"b"})
        self.assertEqual(self.data[study.EARLY]["a"]["status"], "PROVED")
        x = next(r for r in rows if r["method"] == study.EARLY and r["input"] == "a")
        self.assertEqual(x["observations"], "PROVED TIMEOUT TIMEOUT")
        t = next(r for r in totals if r["method"] == study.EARLY and r["cohort"] == "all-retests")
        self.assertEqual((t["trials"], t["hits"], t["always"], t["variable"]), (6, 4, 1, 1))
        d[study.MAIN]["a"]["status"] = "VIOLATED"
        with self.assertRaises(ValueError):
            study.stability(self.info, [self.data, d], ["a"], {"a"}, {"a"})

    def test_wrong_source_or_order(self):
        opts = trial.protocol("dev", study.METHODS, ["a", "b"])
        cfg = dict(opts, source={study.MAIN: trial.poly.DIGEST, study.BASE: trial.SOURCE,
                                 study.EARLY: study.SOURCE_SHA, study.CUTS: study.SOURCE_SHA})
        study.validate(cfg, opts)
        with self.assertRaises(ValueError):
            study.validate(dict(cfg, methods=study.METHODS[::-1]), opts)
        cfg["source"][study.CUTS] = trial.SOURCE
        with self.assertRaises(ValueError):
            study.validate(cfg, opts)

    def test_pairing_and_bad_certificate(self):
        rows = [dict(method=m, sha256="a", order=i, cpu=0, status="TIMEOUT",
                     elapsed_ms=10000, cpu_ms=9000, peak_kib=100) for i, m in enumerate(study.METHODS)]
        cfg = dict(methods=study.METHODS, limit_ms=10000, cpus=[0])
        with TemporaryDirectory() as d:
            def read(batch):
                (Path(d)/"runs.jsonl").write_text(json.dumps(batch)+"\n")
                return trial.report.read_rows(Path(d), self.info, cfg, ["a"])
            read(rows)
            with self.assertRaises(ValueError):
                read(rows[:-1])
            rows[0]["status"] = "PROVED"
            with self.assertRaises(ValueError):
                read(rows)
            rows[0].update(status="VIOLATED", evidence="trace", certificate="bad")
            with self.assertRaises(ValueError):
                read(rows)

    def test_cohort_is_dev_only(self):
        info, *_ = study.cohort()
        identical = dict.fromkeys(study.METHODS, {h: dict(status="UNKNOWN") for h in info})
        keys, fixed, poly = study.focus(info, identical)
        self.assertEqual(len(keys), 18)
        self.assertEqual(len(poly), 4)
        self.assertLessEqual(poly, fixed)
        self.assertLessEqual(fixed, info.keys())
