"""Pair two pinned solvers on Synthetic-Polynomial, separately from CHC-COMP."""
import argparse
from concurrent.futures import ProcessPoolExecutor
from functools import partial
from multiprocessing import get_context
import json
import os
from pathlib import Path
import platform

import z3

from .chc_next import BASE, COMMIT, SOURCE, stage, report
from .chc_deep_gap_report import write_csv
from .chc_relation_cert_report import replay_task

NEW = "sampled-hull"
METHODS = [BASE, NEW]
HULL = "2a93d985e5ba73dfcd7e81bb4217a175274f04b0"
DIGEST = "1bd4619da8ead8f93f8bc3f082bbf18b2e28c4076c8d818f80a457fd00418db9"
MS = 10000


def protocol(cpus):
    sha = stage.base.sha
    return dict(methods=METHODS, commits={BASE: COMMIT, NEW: HULL},
                source={BASE: SOURCE, NEW: DIGEST}, limit_ms=MS, limit_as=stage.base.LIMIT_AS,
                cpus=cpus, runner=sha(Path(stage.__file__)), worker=sha(Path(stage.layers.__file__)),
                timer=sha(Path(stage.run.__file__)), generator=sha(Path(__file__).with_name('polynomial_suite.py')))


def measure(folder, inputs, workers):
    cpus = sorted(os.sched_getaffinity(0))[:workers]
    if workers <= 0 or len(cpus) != workers:
        raise ValueError("invalid number of workers")
    cfg = dict(protocol(cpus), z3=z3.get_version_string(), python=platform.python_version())
    with (folder/"config.json").open("x") as f:
        f.write(json.dumps(cfg, indent=2)+"\n")
    tasks = [(h, inputs[h][1], METHODS[::-1] if i%2 else METHODS, MS)
             for i, h in enumerate(sorted(inputs))]
    with (stage.pinned.package(commit=COMMIT, source_sha256=SOURCE) as base,
          stage.pinned.package(commit=HULL, source_sha256=DIGEST) as new,
          (folder/"runs.jsonl").open("x") as out):
        for batch in stage.run.blocks(tasks, [[c] for c in cpus], stage.job, {BASE: base, NEW: new}):
            out.write(json.dumps(batch, separators=(",", ":"))+"\n")
            out.flush()


def audit(folder, inputs):
    cfg = json.loads((folder/"config.json").read_text())
    cpus = cfg["cpus"]
    if (not cpus or len(set(cpus)) != len(cpus) or
            any(cfg[k] != v for k, v in protocol(cpus).items())):
        raise ValueError("wrong protocol")
    order = {h: METHODS[::-1] if i%2 else METHODS for i, h in enumerate(sorted(inputs))}
    data = {m: {} for m in METHODS}
    for line in (folder/"runs.jsonl").read_text().splitlines():
        batch = json.loads(line)
        h = batch[0]["sha256"]
        if (h not in order or [r["method"] for r in batch] != order.pop(h)
                or len({r["cpu"] for r in batch}) != 1 or batch[0]["cpu"] not in cpus):
            raise ValueError("invalid method pair")
        case, _ = inputs[h]
        want = report.V if case.bug else report.P
        for i, r in enumerate(batch):
            if (h != r["sha256"] or r["order"] != i or not 0 < r["elapsed_ms"] <= MS
                    or r["cpu_ms"] < 0 or r["peak_kib"] < 0
                    or r["status"] not in (want, "TIMEOUT", "UNKNOWN")):
                raise ValueError("invalid observation "+case.name)
            if r["status"] == want:
                types = ("trace", "segments") if case.bug else ("rule-model",)
                if not r.get("certificate") or r.get("evidence") not in types:
                    raise ValueError("missing evidence")
            data[r["method"]][h] = r
    if order:
        raise ValueError("incomplete suite")
    return data


def replay(inputs, data):
    # Generator and verifier use different packages with the same module name.
    # Spawn a clean interpreter before importing anything from loopinv there.
    jobs = [(h, raw, [d[h] for d in data.values() if d[h]["status"] in (report.P, report.V)])
            for h, (_, raw) in inputs.items()]
    with (stage.pinned.package(commit=stage.run.COMMIT, source_sha256=stage.run.SOURCE) as pkg,
          ProcessPoolExecutor(2, mp_context=get_context("spawn")) as pool):
        results = pool.map(partial(replay_task, package=pkg), jobs)
        total = sum(count for count, _ in results)
    if total != sum(len(records) for _, _, records in jobs):
        raise ValueError("incomplete replay")
    print("Frozen E5 replayed", total, "certificates")


def tables(folder, inputs, data, write):
    from . import polynomial_suite as gen
    by_case = {c: h for h, (c, _) in inputs.items()}
    rows, costs = [], []
    for family in (*gen.FAMILIES, "all"):
        group = [c for c in by_case if c.family == family or family == "all"]
        for m, d in data.items():
            hits = report.solved(d)
            safe = [c for c in group if not c.bug]
            plain = [c for c in safe if not c.shear]
            shears = [c for c in safe if c.shear]
            kept = sum(by_case[c] in hits and by_case[c.plain] in hits for c in shears)
            costs.append(dict(family=family, method=m, n=len(group),
                proved=sum(by_case[c] in hits for c in safe),
                violated=sum(by_case[c] in hits for c in group if c.bug),
                plain=sum(by_case[c] in hits for c in plain),
                shear=sum(by_case[c] in hits for c in shears), retained=kept,
                seconds=round(sum(d[by_case[c]]["elapsed_ms"] for c in group)/1000, 3)))
            print(*costs[-1].values())
    for c, h in by_case.items():
        r = dict(name=c.name, sha256=h, plain=by_case[c.plain], expected=report.V if c.bug else report.P)
        for m, d in data.items():
            for k in ("status", "elapsed_ms", "reason"):
                r[m+"_"+k] = d[h][k]
        rows.append(r)
    write_csv(folder, "comparison.csv", rows, write)
    write_csv(folder, "cost.csv", costs, write)


if __name__ == "__main__":
    from . import polynomial_suite as gen
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("folder", type=Path)
    p.add_argument("--workers", type=int, default=8)
    p.add_argument("--run", action="store_true")
    a = p.parse_args()
    inputs = gen.suite(a.folder, a.run)
    print("Validated", len(inputs), "references and", len(inputs)//2, "changes of coordinates", flush=True)
    if a.run:
        measure(a.folder, inputs, a.workers)
    data = audit(a.folder, inputs)
    replay(inputs, data)
    tables(a.folder, inputs, data, a.run)
