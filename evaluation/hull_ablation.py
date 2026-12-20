"""Audit matched, adjacent ablations. Never subtract results across batches."""
import argparse
import json
from pathlib import Path
from statistics import median

from .hull_trials import BASE, MAIN, ROOT, trial, report, write_csv
from .hull_release import EARLY, CUTS, SOURCE_SHA

POLY = ["input-hull", "rank-hull", "lean-hull", EARLY]


def effect(folder, d, a, b):
    left, right = d[a], d[b]
    if set(left) != set(right):
        raise ValueError("unpaired inputs")
    old, new = report.solved(left), report.solved(right)
    same = sorted(old & new)
    if any(left[h]["status"] != right[h]["status"] for h in same):
        raise ValueError("conflicting results")
    def seconds(records, keys):
        return round(sum(records[h]["elapsed_ms"] for h in sorted(keys))/1000, 3)
    diff = [left[h]["elapsed_ms"]-right[h]["elapsed_ms"] for h in same]
    return dict(batch=folder, before=a, after=b, n=len(left),
                old_hits=len(old), new_hits=len(new), gain=len(new-old), loss=len(old-new),
                old_s=seconds(left, left), new_s=seconds(right, right), shared=len(same),
                shared_saved_s=round(sum(diff)/1000, 3),
                shared_median_saved_ms=round(median(diff), 3) if diff else None)


def audit(folder, write):
    with (folder/"poly/config.json").open() as f:
        cfg = json.load(f)
    if any(cfg["source"][m] != SOURCE_SHA for m in POLY):
        raise ValueError("not the release candidate")
    poly = trial(folder/"poly", "poly", POLY)
    chain = [BASE, MAIN, *POLY]
    rows = [effect("poly", poly, a, b) for a, b in zip(chain, chain[1:])]
    rows.append(effect("poly", poly, MAIN, EARLY))
    for batch, group, candidates, a, b in [
        ("early-hull", "multi", ["lean-hull", EARLY], "lean-hull", EARLY),
        ("delta-context", "filters", ["batch-context", "delta-context"], "batch-context", "delta-context"),
        ("conflict-cuts", "filters", ["delta-context", CUTS], "delta-context", CUTS),
    ]:
        data = trial(ROOT/batch, group, candidates)
        rows.append(effect(batch, data, a, b))
    write_csv(folder, "stages.csv", rows, write)
    for r in rows:
        print(*r.values())


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("--write", action="store_true")
    args = parser.parse_args()
    audit(args.folder, args.write)
