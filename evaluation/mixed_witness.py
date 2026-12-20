"""Finite Horn obstruction replay. A positive result rules out one specific language.

Every fact is mandatory. If an edge source belongs to the least representable
cover of mandatory points, every inductive candidate in that language also
contains its target. Hitting a checked error state then refutes that language.
Not hitting a bad point says nothing about existence of a solution.
"""
import argparse
from collections import defaultdict
from functools import lru_cache
from itertools import combinations
import json
from pathlib import Path
import sys

LANGUAGES = ("fixed", "full", "atoms", "exact", "octagon", "convex")


def convex(points, demand, budget):
    """Exact convex-combination test over rationals, on integer observations."""
    import z3
    if demand in points:
        return True
    if len(points) < 2:
        return False
    weights = [z3.Real(f"weight_{i}") for i in range(len(points))]
    solver = z3.Solver()
    solver.add(z3.Sum(weights) == 1, *(w >= 0 for w in weights))
    for col, value in zip(zip(*sorted(points)), demand, strict=True):
        if len(set(col)) == 1:
            if col[0] != value:
                return False
        else:
            solver.add(z3.Sum([x*w for x, w in zip(col, weights, strict=True)]) == value)
    return str(budget.check(solver, "verification")) == "sat"


def forced(bank, facts, steps, errors, mode, budget):
    """Compute forward closure of a finite set of implications, not a BMC path."""
    if mode not in LANGUAGES:
        raise ValueError(mode)
    bits = bank.bits if mode == "fixed" else bank.loop.bool_slots
    ints = [i for i in range(len(bank.loop.state)) if i not in bank.loop.bool_slots]
    exact = mode in ("exact", "octagon", "convex")
    regions = {}
    support = defaultdict(set)

    @lru_cache(maxsize=4096)
    def key(point):
        cube = tuple(point[i] for i in bits)
        if mode == "atoms":
            # The complete truth signature of BOTH signs of every current axis.
            return cube + bank.vector(point)
        return cube

    @lru_cache(maxsize=2048)
    def vector(point):
        if mode == "atoms":
            return ()
        if not exact:
            return bank.vector(point)
        values = [point[i] for i in ints]
        axes = values + [x-y for x, y in combinations(values, 2)]
        if mode != "exact":
            axes.extend(x+y for x, y in combinations(values, 2))
        return tuple(v for x in axes for v in (x, -x))

    def insert(point):
        k = key(point)
        if point in support[k]:
            return
        support[k].add(point)
        vec = vector(point)
        regions[k] = tuple(map(max, vec, regions[k])) if k in regions else vec

    def covers(point):
        k = key(point)
        if k not in regions:
            return False
        if point in support[k]:
            return True
        if any(v > bound for v, bound in zip(vector(point), regions[k], strict=True)):
            return False
        return mode != "convex" or convex(support[k], point, budget)

    for p in facts:
        insert(p)
    pending = list(steps)
    while True:
        budget.remaining_ms()
        remaining = []
        for x, y in pending:
            if covers(x):
                insert(y)
            else:
                remaining.append((x, y))
        if any(covers(x) for x in errors):
            return True
        if len(pending) == len(remaining):
            return False
        pending = remaining


def inspect(h, raw, records, pkg):
    sys.path.insert(0, str(pkg.parent))
    from loopinv import chc, contexts, ice
    from loopinv.provenance import History
    from loopinv.zone_refinement import Partitioned
    from loopinv.context_path import validate_samples
    from .mixed_domain import enrich
    if Path(chc.__file__).parent != pkg:
        raise ValueError("wrong checker")
    p = chc.parse_chc(raw.decode(), timeout_ms=30000)
    contexts.MAX_REGIONS = 512
    base = Partitioned(p.loop, tuple(records[0]["bits"]), {})
    facts, steps, errors = set(), set(), set()
    count = 0
    for rec in records:
        if rec.get("proof"):
            p.check_invariant(rec["proof"], ice.Budget(15000))
        if "log" not in rec:
            continue
        bank = Partitioned(p.loop, tuple(rec["bits"]), {})
        if rec["mode"] == "thresholds":
            enrich(bank, p.loop.constants)
        history = History(p.loop, rec["log"], bank=bank)
        validate_samples(history, ice.Budget(30000))
        for e in history.events:
            if e.source is None:
                facts.add(e.point)
            else:
                steps.add((e.source, e.point))
        errors.add(history.bad)
        count += 1
    result = dict(sha256=h, logs=count, facts=len(facts), edges=len(steps), errors=len(errors))
    for mode in LANGUAGES:
        if not count:
            result[mode] = None
        elif mode == "convex" and result["octagon"] is False:
            result[mode] = False
        else:
            try:
                result[mode] = forced(base, sorted(facts), sorted(steps), sorted(errors),
                                      mode, ice.Budget(8000))
            except ice.SearchStopped:
                result[mode] = None
    for lhs, rhs in (("convex", "octagon"), ("octagon", "exact"), ("exact", "full"),
                     ("atoms", "full"), ("full", "fixed")):
        if result[lhs] and result[rhs] is False:
            raise ValueError("inconsistent domain hierarchy")
    for rec in records:
        if rec["stop"] == "proved":
            field = {"fixed": "fixed", "all_bits": "full", "thresholds": "exact", "split": "atoms"}
            if result[field[rec["mode"]]]:
                raise ValueError("contradictory proof and obstruction")
    if records[0]["stop"] == "collision" and not result["fixed"]:
        raise ValueError("lost original finite collision")
    return result


def run(folder, workers, write):
    from . import hull_release as release
    from .mixed_budget import cohort
    from .chc_deep_gap_report import write_csv
    from .chc_next import stage
    import os
    info, _ = cohort()
    dev = dict(stage.chc26.load_dev())
    from .mixed_records import cases
    batches = list(cases(folder, info).values())
    if sorted(r["sha256"] for r in batches) != list(info):
        raise ValueError("incomplete or unexpected domain records")
    tasks = [(r["sha256"], dev[r["sha256"]], r["stages"]) for r in batches]
    cpus = [[c] for c in sorted(os.sched_getaffinity(0))[:workers]]
    if not cpus or workers < 1:
        raise ValueError("invalid worker count")
    with stage.pinned.package(commit=release.RELEASE, source_sha256=release.SOURCE_SHA) as pkg:
        rows = list(stage.run.blocks(tasks, cpus, inspect, pkg))
    rows.sort(key=lambda r: r["sha256"])
    write_csv(folder, "obstructions.csv", rows, write)
    print(len(rows), "checked", sum(r["logs"] for r in rows), "collision logs")
    for m in LANGUAGES:
        print(m, sum(r[m] is True for r in rows), "obstructions", sum(r[m] is None for r in rows), "missing")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("--workers", type=int, default=8)
    parser.add_argument("--write", action="store_true")
    args = parser.parse_args()
    run(args.folder, args.workers, args.write)
