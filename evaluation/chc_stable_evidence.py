"""Repeat diagnostic wins and validate every witness with the frozen development solver."""

from __future__ import annotations

import argparse
import json
import sys
from concurrent.futures import ThreadPoolExecutor
from functools import partial
from multiprocessing import get_context
from pathlib import Path

from . import chc_baseline as base, chc_native_gap as native, chc_residual_models as models, pinned
from . import chc_stable_gap as run, chc_stable_choices as choices, chc_stable_routes as routes
from . import chc_stable_samples as samples

MODES = run.MODES + choices.MODES + routes.MODES
TRIALS = 3


def targets(mode, profile):
    if mode in run.MODES:
        return set(profile)
    if mode in routes.MODES:
        return {h for h, r in profile.items() if routes.target(mode, r)}
    if mode in choices.MODES:
        return {h for h, r in profile.items() if choices.failed_selection(r)}
    raise ValueError("unknown diagnostic")


def validate(row):
    status = row["status"]
    if status not in ("PROVED", "TIMEOUT", "OOM", "UNKNOWN"):
        raise ValueError(f"unexpected diagnostic outcome: {row.get('reason', status)}")
    if bool(row.get("certificate")) != (status == "PROVED"):
        raise ValueError("unexpected certificate")
    if not 0 < row["elapsed_ms"] <= base.LIMIT_MS or (status == "TIMEOUT" and row["elapsed_ms"] != base.LIMIT_MS):
        raise ValueError("bad diagnostic time")


def read(folder, gap):
    probes = {}
    workers = None
    for mode in MODES:
        config, *rows = map(json.loads, (folder/(mode+".jsonl")).read_text().splitlines())
        workers = workers or config["workers"]
        expected = run.config(mode, workers)
        if mode in choices.MODES:
            expected.update(selector_sha256=base.sha(Path(choices.__file__)), cap=choices.CAP)
        if mode in routes.MODES:
            expected.update(routes_sha256=base.sha(Path(routes.__file__)))
        if config != expected:
            raise ValueError(f"{mode} configuration changed")
        ids = targets(mode, probes["profile"]) if probes else set(gap)
        if [r["sha256"] for r in rows] != sorted(ids):
            raise ValueError("unpaired cohort")
        for r in rows:
            if r["mode"] != mode:
                raise ValueError("wrong method")
            validate(r)
        probes[mode] = {r["sha256"]: r for r in rows}
    return workers, probes


def schedule(probes):
    successful = {(h, m) for m, rows in probes.items() for h, r in rows.items() if r["status"] == "PROVED"}
    return sorted(successful | {(h, "profile") for h, _ in successful})


def measure(job, *, package):
    h, raw, mode, t = job
    if mode in run.MODES:
        result = run.run_one((h, raw, mode), package=package, limit_ms=base.LIMIT_MS, memory=base.LIMIT_AS)
        for key in ("pair_bank", "local_bank"):
            result.pop(key, None)
    else:
        tool = choices if mode in choices.MODES else routes
        result = tool.probe((h, raw), package=package, mode=mode)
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
    h, raw, exports, certs, row = task
    # A fresh process imports only the frozen LoopInv package, including for
    # the finite-sample reconstruction of the actual greedy selector.
    h, evidence = models.one((h, raw, exports, certs), package=package)
    sys.path.insert(0, str(package.parent))
    try:
        return h, dict(models=evidence, fit=samples.analyze(row), certificates=len(certs))
    finally:
        sys.path.pop(0)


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


def collect(folder, workers):
    gap, *_ = run.cohort()
    _, probes = read(folder, gap)
    checks = repeat(probes, workers)
    (folder/"rechecks.jsonl").write_text("\n".join(map(json.dumps, [sources(workers), *checks]))+"\n")
    evidence = replay(probes, checks, workers)
    (folder/"evidence.json").write_text(json.dumps(evidence, sort_keys=True, indent=2)+"\n")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=run.OUT)
    parser.add_argument("--workers", type=int, default=8)
    args = parser.parse_args()
    collect(args.output, args.workers)
