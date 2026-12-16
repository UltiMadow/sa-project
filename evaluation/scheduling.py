"""End-to-end scheduling comparisons. Every invocation starts with a fresh ICE learner."""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import platform
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from time import monotonic

import z3

from loopinv import m41, scheduling, verify
from loopinv.suites import dump
from . import falsification, history_run, pinned, reachability
from .guidance import ACCEL_CONFIG, GUIDE_FRACTION, MAX_ENDPOINTS, NAMES

ROOT = Path("build/scheduling")
TOTAL_MS = history_run.TOTAL_MS
PROFILES = {"recover": verify.RECOVER, "plain": NAMES["plain"],
            "accelerate": "LoopInv (Fixed Acceleration)",
            "schedule-fixed": "LoopInv (Interleaved, Fixed ICE Budget)", "schedule": "LoopInv (Verification)"}
FIELDS = ("suite", "case", "coefficient", "method", "status", "reason", "phase", "via",
          "elapsed_ms", "queries", "replay_ms", "rounds", "samples", "ice_ms", "ice_queries",
          "ice_reason", "probe_ms", "probe_queries", "search_ms", "search_queries", "depth",
          "events", "invariant", "trace")


def inputs(suite):
    if suite == "dev":
        for case in history_run.inputs():
            yield dict(**case, coefficient="")
    elif suite == "regression":
        for item in falsification.inputs(suite):
            yield dict(suite=item.split if item.split in m41.MANIFESTS else "modular",
                       name=item.name, coefficient=item.coefficient, spec=item.spec)
    else:
        raise ValueError(suite)


def settings(suite, cases):
    profiles = {k: v for k, v in PROFILES.items() if suite == "dev" or k != "plain"}
    return dict(suite=suite, profiles=profiles, timeout_ms=TOTAL_MS, options=verify.OPTIONS,
                ice_ms=scheduling.proof_limit(TOTAL_MS), extension_ms=scheduling.proof_limit(TOTAL_MS),
                acceleration=ACCEL_CONFIG,
                guide_fraction=GUIDE_FRACTION, max_endpoints=MAX_ENDPOINTS,
                first=scheduling.FIRST, second=scheduling.SECOND, slice_ms=scheduling.PROBE_MS,
                short_bound=scheduling.SHORT_BOUND,
                inputs_sha256=hashlib.sha256(json.dumps(cases, sort_keys=True).encode()).hexdigest())


def solve(job):
    loop = reachability.parse(job["spec"])
    method = job["method"]
    if method == "recover":
        first = verify.synthesize(loop, **verify.OPTIONS, recover_traces=True, timeout_ms=TOTAL_MS)
        r = verify.summarize(loop, first)
        r.update(phase="ice", via="ice", samples=len(first.history), ice_ms=r["elapsed_ms"],
                 ice_queries=r["queries"], ice_reason=r["reason"], events=[], probe_ms=0,
                 probe_queries=0, search_ms=0, search_queries=0, depth=(first.trace or {}).get("depth"))
        if first.elapsed_ms > TOTAL_MS:
            r.update(status="UNKNOWN", reason="time budget exhausted", trace=None, depth=None, invariant="")
    else:
        r = verify.solve(loop, method, timeout_ms=TOTAL_MS)
    return {k: v for k, v in r.items() if k in FIELDS}


def evaluate(task):
    case, method = task
    started = monotonic()
    r = history_run.isolate("evaluation.scheduling", dict(spec=case["spec"], method=method), timeout=20)
    if r["status"] == "ERROR":
        r.update(elapsed_ms=round((monotonic()-started)*1000, 3), phase="error", via="error")
        print(case["suite"], case["name"], method, r["reason"], flush=True)
    else:
        for key in ("events", "trace"):
            r[key] = json.dumps(r[key], separators=(",", ":")) if r[key] is not None else ""
    return dict(suite=case["suite"], case=case["name"], coefficient=case["coefficient"], method=method, **r)


def run(suite, output, workers):
    cases = list(inputs(suite))
    config = settings(suite, cases)
    methods = list(config["profiles"])
    tasks = [(c, methods[(i+j) % len(methods)]) for i, c in enumerate(cases) for j in range(len(methods))]
    root = output / suite
    root.mkdir(parents=True, exist_ok=True)
    source = Path(m41.__file__).parent
    config.update(python=platform.python_version(), z3=z3.get_version_string(), workers=workers,
                  source_sha256=pinned.fingerprint(source), runner_sha256=m41.digest(Path(__file__)))
    temp = root / "results.partial.csv"
    with temp.open("w", encoding="utf-8", newline="") as stream, ThreadPoolExecutor(workers) as pool:
        writer = csv.DictWriter(stream, fieldnames=FIELDS, lineterminator="\n")
        writer.writeheader()
        for i, row in enumerate(pool.map(evaluate, tasks), 1):
            writer.writerow(row)
            if i % 100 == 0 or i == len(tasks):
                stream.flush()
                print(f"{suite} {i}/{len(tasks)} {row['case']}", flush=True)
    if config["source_sha256"] != pinned.fingerprint(source):
        raise RuntimeError("solver changed during experiment")
    temp.replace(root / "results.csv")
    dump(root / "config.json", dict(**config, csv_sha256=m41.digest(root / "results.csv")))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("suite", nargs="?", choices=("dev", "regression"), default="dev")
    parser.add_argument("--worker", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--workers", type=int, default=8)
    parser.add_argument("--output-dir", type=Path, default=ROOT)
    args = parser.parse_args()
    if args.worker:
        import resource
        resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
        print(json.dumps(solve(json.load(sys.stdin))))
    else:
        run(args.suite, args.output_dir, args.workers)
