"""Development release audit, ablations and rotated retests. Never replace primary rows."""
import argparse
import csv
from pathlib import Path
from statistics import median

from .chc_deep_gap_report import DEEP, ENGINES, comparison, write_csv
from .chc_next import BASE, SOURCE, ROOT, select, cohort, report
from .chc_quadratic import reference_table
from .hull_trials import MAIN, measure, poly, protocol, stage

EARLY = "early-hull"
CUTS = "conflict-cuts"
METHODS = [MAIN, BASE, EARLY, CUTS]
RELEASE = "4d38890df9a7a275cb1f76212e4ddad08c6b9727"
SOURCE_SHA = "fb7587264f16ded57514151056c3299b36fce70ac5a42128ab6d215f3f8e5a52"


def validate(cfg, params):
    if (any(cfg.get(k) != v for k, v in params.items()) or
            cfg["source"] != {MAIN: poly.DIGEST, BASE: SOURCE, EARLY: SOURCE_SHA, CUTS: SOURCE_SHA}):
        raise ValueError("unexpected release source, cohort or method order")


def changed(data):
    if not data:
        raise ValueError("empty comparison")
    ids = set(next(iter(data.values())))
    if any(set(rows) != ids for rows in data.values()):
        raise ValueError("unpaired inputs")
    return {h for h in ids if len({rows[h]["status"] for rows in data.values()}) > 1}


def focus(info, data):
    # Fixed stress set, all four earlier direct successes, both Boolean
    # boundary cases and every primary difference, including tied losses.
    stress = set(select(info, "stress"))
    with (ROOT/"sampled-hull/features.csv").open() as f:
        polynomial = {r["sha256"] for r in csv.DictReader(f)
                      if r["mode"] == "adaptive" and r["status"] == "proved"}
    boundary = {h for h in info if Path(info[h]["input"]).name in
                ("gulwani_cegar2.c_000.smt2", "string_concat-noarr.c_000.smt2")}
    fixed = stress | polynomial | boundary
    if len(fixed) != 18 or not fixed <= info.keys():
        raise ValueError("wrong fixed controls")
    return sorted(fixed | changed(data)), fixed, polynomial


def ablation(info, data):
    for a, b in [(BASE, MAIN), (MAIN, EARLY), (EARLY, CUTS), (MAIN, CUTS), (BASE, EARLY)]:
        for shape in ("all", "multi", "mixed", "integer"):
            ids = sorted(h for h in info if shape == "all" or info[h]["shape"] == shape)
            left, right = data[a], data[b]
            common = sorted(set(ids) & report.solved(left) & report.solved(right))
            row = dict(before=a, after=b, shape=shape, n=len(ids))
            for name, status in (("proof", report.P), ("error", report.V)):
                x, y = (report.solved(d, status) & set(ids) for d in (left, right))
                row[name+"_gain"], row[name+"_loss"] = len(y-x), len(x-y)
            row.update(common=len(common),
                       saved_s=round(sum(left[h]["elapsed_ms"]-right[h]["elapsed_ms"] for h in ids)/1000, 3),
                       common_saved_s=round(sum(left[h]["elapsed_ms"]-right[h]["elapsed_ms"]
                                                for h in common)/1000, 3),
                       median_saved_ms=round(median(left[h]["elapsed_ms"]-right[h]["elapsed_ms"]
                                                   for h in common), 3) if common else None)
            yield row


def stability(info, trials, ids, fixed, polynomial):
    rows, totals = [], []
    for h in ids:
        verdicts = set()
        for m in METHODS:
            obs = [d[m][h] for d in trials]
            states = [r["status"] for r in obs]
            hits = [s for s in states if s in (report.P, report.V)]
            verdicts.update(hits)
            rows.append(dict(sha256=h, input=info[h]["input"], method=m, fixed=int(h in fixed),
                             polynomial=int(h in polynomial), success=len(hits),
                             observations=" ".join(states),
                             elapsed_ms=" ".join(str(r["elapsed_ms"]) for r in obs)))
        if len(verdicts) > 1:
            raise ValueError("conflicting evidence on "+h)
    for cohort_name, keys in (("fixed", fixed), ("polynomial", polynomial), ("all-retests", set(ids))):
        for m in METHODS:
            records = [r for r in rows if r["sha256"] in keys and r["method"] == m]
            times = [float(v) for r in records for v in r["elapsed_ms"].split()]
            totals.append(dict(cohort=cohort_name, method=m, cases=len(records), trials=len(times),
                               hits=sum(r["success"] for r in records),
                               always=sum(r["success"] == len(trials) for r in records),
                               variable=sum(0 < r["success"] < len(trials) for r in records),
                               wall_s=round(sum(times)/1000, 3)))
    return rows, totals


def run(folder, write, workers):
    with stage.pinned.package(commit=RELEASE, source_sha256=SOURCE_SHA) as pinned:
        if stage.pinned.fingerprint(pinned) != SOURCE_SHA:
            raise ValueError("release fingerprint changed")
    info, *_ = cohort()
    cfg, data = report.read(folder, info)
    validate(cfg, protocol("dev", METHODS, sorted(info)))
    if len(info) != 805:
        raise ValueError("wrong development partition")
    ids, fixed, polynomial = focus(info, data)
    trials = [data]
    for i in (1, 2):
        sub = folder/("repeat"+str(i))
        params = protocol("release-repeat", METHODS[i:]+METHODS[:i], ids)
        if write:
            dev = dict(stage.chc26.load_dev())
            measure(sub, {h: dev[h] for h in ids}, params, workers)
        meta, d = report.read(sub, info)
        validate(meta, params)
        if any(meta[k] != cfg[k] for k in ("z3", "python")):
            raise ValueError("changed runtime")
        if workers:
            report.replay(d, workers)
        trials.append(d)
    rows, totals = stability(info, trials, ids, fixed, polynomial)
    write_csv(folder, "retest.csv", rows, write)
    write_csv(folder, "stability.csv", totals, write)
    write_csv(folder, "ablation.csv", list(ablation(info, data)), write)
    write_csv(folder, "reference.csv", list(reference_table(info, data)), write)
    safe = {h for h, r in info.items() if r["label"] in ("sat", "sat_validated")}
    missing = safe - report.solved(data[EARLY], report.P)
    ext = []
    for r in comparison(info, {DEEP: data[EARLY]}, missing):
        r["only_early"] = r.pop("only_deep")
        ext.append(r)
    write_csv(folder, "external.csv", ext, write)
    diff = changed(data)
    details = []
    for h in sorted(diff | missing):
        proofs = [m for m in ENGINES if info[h][m] == report.P]
        row = dict(sha256=h, input=info[h]["input"], shape=info[h]["shape"],
                   residual=int(h in missing), change=int(h in diff), external=" ".join(proofs))
        row.update({m: data[m][h]["status"] for m in METHODS})
        details.append(row)
    write_csv(folder, "changes.csv", details, write)
    print("verified", len(data[MAIN]), "four-way trials,", len(ids), "retests per round")
    for row in totals:
        print(*row.values())


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("--workers", type=int, default=0)
    parser.add_argument("--run", action="store_true")
    args = parser.parse_args()
    if args.run and args.workers <= 0:
        parser.error("specify workers to run")
    run(args.folder, args.run, args.workers)
