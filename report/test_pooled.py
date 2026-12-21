"""Cross-check the paper tables against first-run records without invoking a solver."""
import csv
import json
import math
import tempfile
import unittest
from collections import Counter, defaultdict
from pathlib import Path

from .archive_ablation import archive, FILES
from .external_records import METHODS

HERE = Path(__file__).resolve().parent
BASE = HERE.parent / "benchmarks/chc26"


def csvrows(path):
    with path.open(encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))


class PooledReport(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.scores = {r["method"]:r for r in csvrows(HERE/"scores.csv")}
        cls.raw = defaultdict(dict)
        for r in csvrows(BASE/"formal-dev/comparison.csv"):
            for m in cls.scores.keys() - set(METHODS):
                cls.raw[r["sha256"]][m] = (r[m], float(r[m+"_elapsed_ms"]))
        cls.original = {h for h in cls.raw}
        for folder, name in [(BASE/"formal-holdout", "observations"), (HERE/"supplement", "addendum")]:
            for r in csvrows(folder/(name+".csv")):
                h, m = r["sha256"], r["method"]
                if h in cls.original or m in cls.raw[h]:
                    raise AssertionError("repeated task-method pair")
                cls.raw[h][m] = (r["status"], float(r["elapsed_ms"]))
        for r in csvrows(HERE/"external/observations.csv"):
            h, m = r["sha256"], r["method"]
            if h not in cls.raw or m not in METHODS or m in cls.raw[h]:
                raise AssertionError("unexpected external record")
            cls.raw[h][m] = (r["status"], float(r["elapsed_ms"]))
        cls.hits = {"PROVED", "VIOLATED"}

    def test_unique_and_consistent(self):
        self.assertEqual(len(self.scores), 16)
        self.assertEqual(len(self.raw), 1151)
        for methods in self.raw.values():
            self.assertEqual(methods.keys(), self.scores.keys())
            self.assertLessEqual(len(self.hits & {status for status, _ in methods.values()}), 1)
            self.assertNotEqual(methods["Incremental BMC"][0], "PROVED")
            self.assertNotEqual(methods["ice-dt"][0], "VIOLATED")

    def test_denominators_and_times(self):
        for method, row in self.scores.items():
            outcomes = [block[method] for block in self.raw.values()]
            counts = Counter(s for s, _ in outcomes)
            for code in ("PROVED", "VIOLATED", "UNKNOWN", "TIMEOUT"):
                self.assertEqual(int(row[code.lower()]), counts[code])
            n = counts["PROVED"] + counts["VIOLATED"]
            self.assertEqual(int(row["solved"]), n)
            self.assertEqual(row["pct"], f"{100*n/1151:.2f}")
            self.assertEqual(1151-n, int(row["unsolved"]))
            wall = math.fsum(t for _, t in outcomes)/1000
            penalty = sum(t if s in self.hits else 20000 for s,t in outcomes)/1151000
            self.assertAlmostEqual(wall, float(row["wall_s"]), delta=.00501)
            self.assertAlmostEqual(penalty, float(row["par2_s"]), delta=.000501)

    def test_five_method_baseline_unchanged(self):
        keys = ["context-steady", "spacer", "golem-spacer", "eldarica", "ice-dt"]
        expected = [988, 969, 959, 508, 232]
        pooled = csvrows(HERE/"overall.csv")
        self.assertEqual([int(x["solved"]) for x in pooled if x["id"] in keys], expected)
        solo = Counter()
        for block in self.raw.values():
            wins = [k for k in keys if block[k][0] in self.hits]
            if len(wins) == 1:
                solo[wins[0]] += 1
        for k, total in zip(keys, expected, strict=True):
            self.assertEqual(total, int(self.scores[k]["solved"]))
        self.assertEqual(solo["context-steady"], 31)

    def test_eight_methods_and_unique_directions(self):
        primary = {r["id"]: r for r in csvrows(HERE/"overall.csv")}
        old = set(primary) - set(METHODS)
        self.assertEqual(old, {"context-steady", "spacer", "golem-spacer", "eldarica", "ice-dt"})
        self.assertEqual(len(primary), 8)
        solo, added, prior, union = Counter(), Counter(), set(), set()
        rows = csvrows(HERE/"coverage.csv")
        self.assertEqual(len(rows), 1151)
        self.assertEqual({r["sha256"] for r in rows}, set(self.raw))
        for r in rows:
            h = r["sha256"]
            block = self.raw[h]
            hits = {m for m in primary if block[m][0] in self.hits}
            if hits & old:
                prior.add(h)
            if hits:
                union.add(h)
            if len(hits) == 1:
                m, = hits
                solo[m, block[m][0]] += 1
                self.assertEqual(r["unique"], m)
            else:
                self.assertFalse(r["unique"])
            if hits and not hits & old:
                added[r["label"]] += 1
            self.assertEqual(int(r["newly_covered"]), int(bool(hits) and not hits & old))
            self.assertEqual(int(r["solved_by"]), len(hits))
            for m in primary:
                self.assertEqual((r[m], float(r[m+"_ms"])), block[m])
        self.assertEqual(len(prior), 1081)
        combined = csvrows(HERE/"contributors.csv")[-1]
        self.assertEqual(len(union) - len(prior), int(combined["new"]))
        self.assertEqual(added["unsat"], int(combined["new_bugs"]))
        self.assertEqual(added["sat"] + added["sat_validated"], int(combined["new_proofs"]))
        for m, r in primary.items():
            self.assertEqual(int(r["unique_proofs"]), solo[m, "PROVED"])
            self.assertEqual(int(r["unique_bugs"]), solo[m, "VIOLATED"])
            self.assertEqual(int(r["unique_total"]), solo[m, "PROVED"] + solo[m, "VIOLATED"])
            self.assertEqual(r["proof_pct"], f'{100*int(self.scores[m]["proved"])/743:.2f}')
            bugs = f'{100*int(self.scores[m]["violated"])/396:.2f}'
            self.assertEqual(r["bug_pct"], "" if m == "ice-dt" else bugs)
            for key in ("solved", "wall_s", "par2_s"):
                self.assertEqual(r[key], self.scores[m][key])
        for r in csvrows(HERE/"cutoffs.csv"):
            c = Counter(b[r["method"]][0] for b in self.raw.values()
                        if b[r["method"]][1] <= 1000 * int(r["seconds"]))
            self.assertEqual([int(r[k]) for k in ("proof", "bug", "solved")],
                             [c["PROVED"], c["VIOLATED"], c["PROVED"] + c["VIOLATED"]])

    def test_paired_changes(self):
        changes = defaultdict(set)
        for c in csvrows(HERE/"changes.csv"):
            key = (c["before"], c["after"])
            self.assertNotIn(c["sha256"], changes[key])
            changes[key].add(c["sha256"])
        for r in csvrows(HERE/"pairs.csv"):
            a, b = r["before"], r["after"]
            delta, common, different = [], [], set()
            for h, block in self.raw.items():
                old, t = block[a]
                new, u = block[b]
                if old in self.hits and new in self.hits:
                    common.append(u-t)
                elif (old in self.hits) != (new in self.hits):
                    different.add(h)
                    delta.append((old if old in self.hits else new, old in self.hits))
            self.assertEqual(different, changes[a,b])
            self.assertEqual(len(common), int(r["common"]))
            self.assertAlmostEqual(math.fsum(common)/1000, float(r["time_delta_s"]), delta=.000006)
            for status, name in [("PROVED", "proof"), ("VIOLATED", "bug")]:
                self.assertEqual(delta.count((status, True)), int(r[name+"_loss"]))
                self.assertEqual(delta.count((status, False)), int(r[name+"_gain"]))

    def test_variants_against_final(self):
        methods = ["quadratic-chc", "sampled-hull", "early-hull", "context-flow",
                   "context-split", "context-axis", "context-affine", "context-steady"]
        rows = csvrows(HERE/"variants.csv")
        self.assertEqual([r["method"] for r in rows], methods)
        reference = methods[-1]
        for r in rows:
            m = r["method"]
            with self.subTest(method=m):
                self.assertTrue(r["policy"] and r["difference"])
                final_only = variant_only = 0
                for block in self.raw.values():
                    main = block[reference][0] in self.hits
                    other = block[m][0] in self.hits
                    final_only += main and not other
                    variant_only += other and not main
                self.assertEqual(int(r["final_only"]), final_only)
                self.assertEqual(int(r["variant_only"]), variant_only)
                self.assertEqual(int(r["net_final"]), final_only - variant_only)
                self.assertEqual(int(r["net_final"]), int(self.scores[reference]["solved"])
                                 - int(self.scores[m]["solved"]))

    def test_ablation_progression(self):
        methods = [r["method"] for r in csvrows(HERE/"variants.csv")]
        cases = defaultdict(dict)
        for r in csvrows(HERE/"ablation_cases.csv"):
            h, m = r["sha256"], r["method"]
            self.assertNotIn(m, cases[h])
            self.assertEqual(self.raw[h][m], (r["status"], float(r["elapsed_ms"])))
            cases[h][m] = r
        expected = {h for h, block in self.raw.items()
                    if 0 < sum(block[m][0] in self.hits for m in methods) < len(methods)}
        self.assertEqual(set(cases), expected)
        self.assertEqual(len(expected), 48)
        for block in cases.values():
            self.assertEqual(list(block), methods)

        def gained(index, status="PROVED"):
            a, b = methods[index-1:index+1]
            return [block for block in cases.values() if block[a]["status"] not in self.hits
                    and block[b]["status"] == status]

        def example(path_fragment, indices):
            [block] = [b for b in cases.values() if path_fragment in b[methods[0]]["input"]]
            return [(block[methods[i]]["status"], round(float(block[methods[i]]["elapsed_ms"])/1000, 2))
                    for i in indices]

        timeout = ("TIMEOUT", 10.0)
        self.assertEqual(example("dillig37.c", range(8)),
                         [timeout]*4 + [("PROVED", 6.77), timeout, timeout, ("PROVED", 7.32)])
        self.assertEqual(example("square_twice", (0, 1, 2, 7)),
                         [timeout, ("PROVED", 9.10), ("PROVED", 4.55), ("PROVED", 4.58)])
        fits = gained(1)
        self.assertEqual(len(fits), 4)
        reason = "sampled polynomial summaries verified on original edges"
        for m, seconds in zip(methods[1:3], (25.93, 17.28), strict=True):
            self.assertTrue(all(b[m]["status"] == "PROVED" and b[m]["reason"] == reason for b in fits))
            self.assertEqual(round(sum(float(b[m]["elapsed_ms"]) for b in fits)/1000, 2), seconds)
        self.assertEqual(len(gained(2)), 3)
        self.assertFalse(any(b[methods[2]]["reason"] == reason for b in gained(2)))
        self.assertEqual(sum(b[methods[3]]["reason"].startswith("Boolean contexts ")
                             for b in gained(3)), 5)
        for i, count in ((4, 1), (5, 1), (6, 11)):
            self.assertEqual(sum(b[methods[i]]["reason"].startswith(methods[i] + " ")
                                 for b in gained(i)), count)
        extra = [b[methods[-1]] for b in gained(7, "VIOLATED")]
        self.assertEqual(len(extra), 4)
        self.assertTrue(all(r["phase"] == "completion" and "metros" in r["input"] for r in extra))
        errors = {r["sha256"]:r for r in csvrows(HERE/"errors.csv")}
        self.assertEqual(sorted(int(errors[r["sha256"]]["main_depth"]) for r in extra), [22,22,22,32])

    def test_group_sampling(self):
        for row in csvrows(HERE/"intervals.csv"):
            self.assertEqual(int(row["groups"]), 231)
            self.assertEqual(int(row["draws"]), 10000)
            self.assertEqual(sum(int(row[k]) for k in ("win", "tie", "loss")), 231)
            self.assertLess(float(row["low_pp"]), float(row["high_pp"]))

    def test_counterexample_partitions(self):
        cases = csvrows(HERE/"errors.csv")
        self.assertEqual(len({r["sha256"] for r in cases}), 396)
        for r in cases:
            for m,k in [("context-steady", "main"), ("Incremental BMC", "bmc")]:
                self.assertEqual(self.raw[r["sha256"]][m][0], r[k])
                self.assertEqual(bool(r[k+"_depth"]), r[k] == "VIOLATED")
        left = [r for r in cases if r["main"] != r["bmc"] and r["main"] == "VIOLATED"]
        right = [r for r in cases if r["main"] != r["bmc"] and r["bmc"] == "VIOLATED"]
        self.assertEqual(sorted(int(r["main_depth"]) for r in left), [40, 200, 601, 1000])
        self.assertEqual(len(right), 19)
        self.assertEqual({r["family"] for r in right}, {"lustre/metros"})
        self.assertTrue(all(31 <= int(r["bmc_depth"]) <= 42 for r in right))

    def test_partial_archive_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp)
            for name in FILES:
                (src/name).write_text(json.dumps(dict(phase="RUNNING", count=2768)))
            with self.assertRaises(ValueError):
                archive(src, src/"export")
            self.assertFalse((src/"export").exists())


if __name__ == "__main__":
    unittest.main()