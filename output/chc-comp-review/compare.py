"""Recompute coverage from the CHC-COMP 2026 LIA-Lin Solver Track and LoopInv.
Run from sa-project: python output/chc-comp-review/compare.py [BenchExec HTML]
Source: https://chc-comp.github.io/chc-comp-2026/tables/results-LIA-Lin-solver.table.html
The local and official resource budgets differ. The joins measure set overlaps,
never same-budget performance. No solver or network access is required.
"""
import csv
import hashlib
import json
import sys
from collections import Counter
from pathlib import Path

OUT = Path(__file__).resolve().parent
ROOT = OUT.parents[1]
DATA = ROOT / "benchmarks/chc26"
HTML = ROOT / "build/chc26/roadmap/official.html"
DIGEST = "32f1743337af11e71221b90b3c8a7ae7cffddef6584bb7359967c1a1af8b9fe2"
MAIN = "context-steady"
LOCAL = [MAIN, "spacer", "golem-spacer", "eldarica", "ice-dt"]
# Correct, wrong and number of tasks from the published Solver Track grid.
# https://chc-comp.github.io/chc-comp-2026/tables/index.html
EXPECTED = {"golem": (1259, 0, 1406), "loat": (1221, 5, 1406),
            "spacer": (1181, 0, 1406), "mucyc": (1160, 0, 1406),
            "eldarica": (972, 0, 1406), "pcsat": (806, 0, 1406),
            "theta": (625, 0, 984), "z4": (127, 2, 1406)}


def read(path):
    with (DATA / path).open(encoding="utf-8", newline="") as f:
        yield from csv.DictReader(f)


def save(path, rows):
    with (OUT / path).open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=rows[0].keys(), lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def main(html):
    if not __debug__:
        raise ValueError("Run without -O to keep the consistency checks enabled")
    blob = html.read_bytes()
    assert hashlib.sha256(blob).hexdigest() == DIGEST, "Check the new snapshot before use"
    bench, _ = json.JSONDecoder().raw_decode(blob.decode().split("const data = ", 1)[1])
    print(bench["head"]["limit"]["content"][0][0])
    rows = {r["id"][0]: r for r in bench["rows"]}
    inv = {r["task"]: r for r in read("inventory.csv")}
    assert len(rows) == len(bench["rows"]) == len(inv) == 1406 and inv.keys() == rows.keys()
    selected = {s.removeprefix("./") for name in ("dev.set", "holdout.set")
                for s in (DATA / name).read_text().splitlines()}
    ids = {inv[t]["sha256"] for t in selected}
    assert len(ids) == len(selected) == 1151
    local, labels = {}, {}
    for r in read("formal-dev/comparison.csv"):
        h = r["sha256"]
        assert h not in local
        local[h] = {m: r[m] for m in LOCAL}
        labels[h] = r["label"]
    for r in read("formal-holdout/observations.csv"):
        h, m = r["sha256"], r["method"]
        assert m not in local.setdefault(h, {}) and labels.setdefault(h, r["label"]) == r["label"]
        local[h][m] = r["status"]
    assert local.keys() == ids and all(set(b) == set(LOCAL) for b in local.values())
    solved = {m: {h for h, b in local.items() if b[m] in ("PROVED", "VIOLATED")} for m in LOCAL}
    assert [len(solved[m]) for m in LOCAL] == [988, 969, 959, 508, 232]
    ours = solved[MAIN]
    unique = ours - set.union(*(solved[m] for m in LOCAL[1:]))
    unsolved = ids - set.union(*solved.values())
    assert len(unique) == 31 and len(unsolved) == 70
    index = {t["benchmarkname"]: i for i, t in enumerate(bench["tools"])}
    assert index.keys() == EXPECTED.keys()
    official = {m: set() for m in EXPECTED}
    totals, subset = {m: Counter() for m in EXPECTED}, {m: Counter() for m in EXPECTED}
    detail, wrong = [], []
    for task, r in rows.items():
        expected = r["id"][1]
        h = inv[task]["sha256"]
        use = task in selected
        entry = dict(task=task, sha256=h, reference=expected, included=int(use))
        if use:
            assert expected == ("false" if labels[h] == "unsat" else "true")
            entry.update(label=labels[h], local_unique=int(h in unique), local_five_miss=int(h in unsolved))
            entry.update({"local_"+m: local[h][m] for m in LOCAL})
        for m, j in index.items():
            item = r["results"][j]
            cat = item["category"]
            if cat in ("correct", "wrong"):
                answer = item["values"][0]["raw"]
                assert (answer == expected) == (cat == "correct")
            if cat == "wrong":
                wrong.append(dict(solver=m, task=task, reference=expected, answer=answer, included=int(use)))
            code = ("sat" if expected == "true" else "unsat") if cat == "correct" else cat
            totals[m][code] += 1
            if use:
                subset[m][code] += 1
                entry["competition_"+m] = code
                if cat == "correct":
                    official[m].add(h)
        if use:
            detail.append(entry)
    summary = []
    for m, hit in official.items():
        all_, part = totals[m], subset[m]
        n = 1406 - all_["empty"]
        correct = all_["sat"] + all_["unsat"]
        assert (correct, all_["wrong"], n) == EXPECTED[m]
        assert len(hit) == part["sat"] + part["unsat"]
        summary.append(dict(solver=m, eligible=int(m != "spacer"), full_tasks=n,
                            full_sat=all_["sat"], full_unsat=all_["unsat"], full_correct=correct,
                            full_wrong=all_["wrong"], subset_tasks=1151-part["empty"],
                            subset_sat=part["sat"], subset_unsat=part["unsat"], subset_correct=len(hit),
                            subset_wrong=part["wrong"], competition_only_vs_loopinv=len(hit-ours),
                            loopinv_only_vs_competition=len(ours-hit), covers_local_unique=len(hit&unique),
                            covers_local_five_miss=len(hit&unsolved)))
    save("summary.csv", summary)
    save("matched.csv", sorted(detail, key=lambda r: r["task"]))
    save("wrong.csv", wrong)
    print("Paired tasks:", len(detail), "Official wrong answers:", len(wrong))
    for m, s in official.items():
        print(m, len(s), "covers", len(s & unique), "of 31 and", len(s & unsolved), "of 70")
    cover = official["golem"] | official["loat"]
    print("Golem or LoAT:", len(cover & unique), "of 31 and", len(cover & unsolved), "of 70")


if __name__ == "__main__":
    main(Path(sys.argv[1]) if len(sys.argv) > 1 else HTML)
