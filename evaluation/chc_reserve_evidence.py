"""Audit and replay isolated diagnostics and fit the final sample conflicts offline."""

from __future__ import annotations

import argparse
import json
from concurrent.futures import ThreadPoolExecutor
from functools import partial
from multiprocessing import get_context
from pathlib import Path

from . import chc_baseline as base, chc_native_gap as native, chc_residual_models as models, pinned
from . import chc_reserve_gap as run, chc_reserve_routes as routes
from . import chc_stable_samples as samples, chc_residual_samples as masks
from .chc_stable_evidence import validate, schedule

MODES = run.MODES + routes.MODES
TRIALS = 3


class Ternary:
    """Iterate rejection masks without materializing a cubic collection."""
    def __init__(self, base_columns, rows):
        self.base = base_columns
        self.rows = rows

    def __iter__(self):
        yield from self.base
        for single,pairs in self.rows:
            for x in single:
                for y in pairs:
                    if x&y:
                        yield x&y


def local_fit(bank):
    """Global closure over implication edges with a distinct vocabulary at each location."""
    def state(point):
        i,p = point
        return (i,*p[:bank["blocks"][str(i)]["width"]])

    examples = []
    for a,b in bank["observations"]:
        if a is None:
            examples.append(("initialization",state(b),None))
        elif b is None:
            examples.append(("exit",state(a),None))
        else:
            examples.append(("preservation",state(a),state(b)))
    data = masks.points(examples)
    base_columns = set()
    extra_rows = []
    extras = {k:set() for k in ("mod","cuts","triples")}
    for key,block in bank["blocks"].items():
        idx = [j for j,p in enumerate(data[0]) if p[0]==int(key)]
        if not idx:
            continue
        points = [data[0][j][1:] for j in idx]
        slots = range(block["width"])
        linear = masks.directions(points,block["axes"],block["constants"])
        pairs = masks.crossed(linear,linear)
        columns = linear | pairs | {(1<<len(idx))-1}
        for a,b in zip(block["equalities"],block["bounds"],strict=True):
            columns.add(sum(1<<j for j,p in enumerate(points)
                            if sum(x*y for x,y in zip(a,p,strict=True))!=b))

        def lift(values):
            if len(idx)==len(data[0]):
                return values
            return {sum(1<<j for i,j in enumerate(idx) if (mask>>i)&1) for mask in values}

        base_columns.update(lift(columns))
        extras["mod"].update(lift(samples.modular(points,slots)))
        extras["cuts"].update(lift(masks.directions(points,block["axes"])))
        extras["triples"].update(lift(masks.directions(points,samples.triples(slots),block["constants"])))
        extra_rows.append((lift(linear),lift(pairs)))
    result = {"base":masks.consistent(data,base_columns),"points":len(data[0])}
    if not result["base"]:
        for k,extra in extras.items():
            result[k] = masks.consistent(data,base_columns|extra)
        result["or3"] = masks.consistent(data,Ternary(base_columns,extra_rows))
        result["convex"] = masks.convex(data,[0])
    return result


def fit(row):
    if row.get("status")=="PROVED":
        return {}
    if "pair_bank" in row and row["pair"].get("arithmetic") and not row["pair"]["viable"]:
        bank = row["pair_bank"]
        return dict(base=False,points=len(masks.points(bank["examples"])[0]),**samples.pair_fit(bank))
    if "local_bank" in row and not row.get("pair"):
        result = local_fit(row["local_bank"])
        if result["base"] != row["location"]["viable"]:
            raise ValueError("inconsistent local closure")
        return result
    return {}


def read(folder,gap):
    probes = {}
    workers = None
    for mode in MODES:
        config,*rows = map(json.loads,(folder/(mode+".jsonl")).read_text().splitlines())
        workers = workers or config["workers"]
        expected = run.config(mode,workers)
        if mode in routes.MODES:
            expected.update(routes_sha256=base.sha(Path(routes.__file__)),
                            direct_sha256=base.sha(Path(routes.__file__).with_name("chc_stable_routes.py")))
        if config!=expected:
            raise ValueError("mismatched settings "+mode)
        ids = set(gap) if mode in run.MODES else {
            h for h,r in probes["profile"].items() if routes.target(mode,r)}
        if [r["sha256"] for r in rows]!=sorted(ids):
            raise ValueError("incomplete or reordered probe")
        for r in rows:
            if r["mode"] != mode:
                raise ValueError("incorrect mode")
            validate(r)
        probes[mode] = {r["sha256"]:r for r in rows}
    return workers,probes


def measure(job, *, package):
    h, raw, mode, t = job
    if mode in run.MODES:
        result = run.run_one((h, raw, mode), package=package, limit_ms=base.LIMIT_MS, memory=base.LIMIT_AS)
        for key in ("pair_bank", "local_bank"):
            result.pop(key, None)
    else:
        result = routes.probe((h, raw), package=package, mode=mode)
    validate(result)
    return dict(result, trial=t)


def repeat(probes, workers):
    pairs = schedule(probes)
    inputs = native.inputs_for({h: True for h, _ in pairs})
    checks = []
    with pinned.package(commit=run.COMMIT, source_sha256=run.SOURCE) as package:
        with ThreadPoolExecutor(workers) as pool:
            for t in range(TRIALS):
                todo = pairs if t % 2 == 0 else reversed(pairs)
                jobs = [(h, inputs[h], mode, t+1) for h, mode in todo]
                checks.extend(pool.map(partial(measure, package=package), jobs))
                print("Paired diagnostic repeats", t+1, len(checks), flush=True)
    return checks


def one(task, *, package):
    h,raw,exports,certs,row = task
    h,evidence = models.one((h,raw,exports,certs),package=package)
    return h,dict(models=evidence,fit=fit(row),certificates=len(certs))


def replay(probes, checks, workers):
    profile = probes["profile"]
    inputs = native.inputs_for(profile)
    exports = models.checked_exports(profile)
    tasks = []
    for h in sorted(profile):
        rows = [r[h] for r in probes.values() if h in r] + [r for r in checks if r["sha256"] == h]
        certs = [r["certificate"] for r in rows if r["status"] == "PROVED"]
        tasks.append((h, inputs[h], exports[h], certs, profile[h]))
    with pinned.package(commit=run.COMMIT, source_sha256=run.SOURCE) as package:
        with get_context("spawn").Pool(workers, maxtasksperchild=1) as pool:
            evidence = dict(pool.map(partial(one, package=package), tasks, chunksize=1))
    print("Verified", sum(r["certificates"] for r in evidence.values()), "LoopInv proofs and",
          sum(len(r["models"]) for r in evidence.values()), "native models", flush=True)
    return evidence


def sources(workers):
    from . import chc_native_check, chc_residual_samples
    files = [Path(__file__), Path(chc_native_check.__file__), Path(models.__file__),
             Path(chc_residual_samples.__file__), Path(samples.__file__),
             native.ARCHIVE/"checks.json", native.ARCHIVE/"models.jsonl"]
    return dict(workers=workers, trials=TRIALS, inputs={p.name: base.sha(p) for p in files})


def check_schedule(probes,settings,checks):
    if settings != sources(settings["workers"]):
        raise ValueError("changed diagnostic sources")
    expected = sorted((h,m,t) for h,m in schedule(probes) for t in range(1,TRIALS+1))
    if sorted((r["sha256"],r["mode"],r["trial"]) for r in checks) != expected:
        raise ValueError("incomplete paired repeats")
    for r in checks:
        validate(r)


def collect(folder, workers):
    gap, *_ = run.cohort()
    _, probes = read(folder, gap)
    path = folder/"rechecks.jsonl"
    if not path.exists():
        checks = repeat(probes,workers)
        path.write_text("\n".join(map(json.dumps,[sources(workers),*checks]))+"\n")
    settings,*checks = map(json.loads,path.read_text().splitlines())
    check_schedule(probes,settings,checks)
    evidence = replay(probes, checks, workers)
    (folder/"evidence.json").write_text(json.dumps(evidence, sort_keys=True, indent=2)+"\n")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=run.OUT)
    parser.add_argument("--workers", type=int, default=8)
    args = parser.parse_args()
    collect(args.output, args.workers)
