"""Vary the control bits, integer arguments and cut sets independently.

Record sufficient vocabularies for specific validated external formulas. Search
for stronger *necessary* information by requiring exact visible coordinates
on every bridge. Negative bounded search results are always inconclusive.
"""
import argparse
from itertools import combinations
import json
import os
from pathlib import Path
import sys

import z3

from . import hull_release as release
from .chc_next import stage
from .mixed_budget import cohort
from .mixed_domain import enrich
from .mixed_evidence import equivalent
from .mixed_signatures import search


def expand(bank, coords):
    bank.axes = list(combinations([*coords, None], 2))
    for k, state in enumerate(bank.frames):
        terms = [state[i] if j is None else state[i]-state[j] for i, j in bank.axes]
        bank.exprs[k] = [t for v in terms for t in (v, -v)]
    bank.atoms = None


def agrees(path, slots):
    return all(a[k] == b[k] for a, b in zip(path[::2], path[1::2], strict=True) for k in slots)


def work(h, raw, links, fits, models, pkg):
    sys.path.insert(0, str(pkg.parent))
    from loopinv import chc, ice
    from loopinv.zone_refinement import Partitioned
    from .chc_native_check import terms
    if Path(chc.__file__).parent != pkg:
        raise ValueError("wrong frozen source")
    p = chc.parse_chc(raw.decode(), timeout_ms=30000)
    loop = p.loop
    full = tuple(loop.bool_slots)
    ints = tuple(i for i in range(len(loop.state)) if i not in full)
    visible = full+ints[:10]
    bank = Partitioned(loop, full, {})
    record = dict(sha256=h, ints=ints, controls=full, cuts=bank.cuts, models=[])
    if len(ints) > 10 and not fits:
        old = links["full"]
        if old.get("path") and agrees(old["path"], visible):
            record["strict"] = dict(stop="obstruction", depth=old["depth"], path=old["path"],
                                    bridges=old["bridges"], reused=True)
        else:
            record["strict"] = search(loop, bank, visible, limit=12000, depth=32)
    if not fits and models:
        wide = Partitioned(loop, full, {})
        expand(wide, ints)
        dense = Partitioned(loop, full, {})
        enrich(dense, loop.constants)
        both = Partitioned(loop, full, {})
        expand(both, ints)
        enrich(both, loop.constants)
        record["dense_cuts"] = dense.cuts
        for m in models:
            (args, cs), = terms(p, m["model"]).values()
            def test(b, slots):
                try:
                    return equivalent(b, args, cs, slots, ice.Budget(3500))
                except ice.SearchStopped:
                    return "timeout"
            active = "fits" if len(ints)<=10 else test(bank, visible)
            thresholds = "different" if active=="different" else test(dense, full)
            axes = "different" if len(ints)<=10 else test(wide, full)
            if len(ints)<=10:
                total = thresholds
            elif "fits" in (thresholds, axes):
                total = "fits"
            else:
                total = test(both, full)
            record["models"].append(dict(engine=m["engine"], active=active, thresholds=thresholds,
                                         axes=axes, both=total))
    return record


def run(folder, workers):
    from collections import defaultdict, Counter
    import csv
    info, ext = cohort()
    dev = dict(stage.chc26.load_dev())

    def rows(name):
        from .mixed_records import records
        return records(folder, name)
    links = {r["sha256"]: r for r in rows("bridges")}
    models = defaultdict(list)
    for name in ("models", "retry"):
        for r in rows(name):
            if r["status"] == "exported":
                models[r["sha256"]].append(r)
    with (folder/"model_checks.csv").open() as f:
        checks = list(csv.DictReader(f))
    if any(c["check"] != "valid" for c in checks) or sorted(
            (c["sha256"], c["engine"]) for c in checks) != sorted(
            (h, m) for h, methods in ext.items() for m in methods):
        raise ValueError("incomplete model checks")
    fits = {c["sha256"] for c in checks if c["full"] == "fits"}
    tasks = [(h, dev[h], links[h], h in fits, models[h]) for h in info]
    cpus = [[c] for c in sorted(os.sched_getaffinity(0))[:workers]]
    if not cpus or workers < 1:
        raise ValueError("invalid worker count")
    with (stage.pinned.package(commit=release.RELEASE, source_sha256=release.SOURCE_SHA) as pkg,
          (folder/"ladder.jsonl").open("x") as out):
        for r in stage.run.blocks(tasks, cpus, work, pkg):
            out.write(json.dumps(r, separators=(",", ":"))+"\n")
            out.flush()
            print(r["sha256"][:6], r.get("strict", {}).get("stop", ""), Counter(
                k for m in r["models"] for k in m if m[k]=="fits"), flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("--workers", type=int, default=10)
    args = parser.parse_args()
    run(args.folder, args.workers)
