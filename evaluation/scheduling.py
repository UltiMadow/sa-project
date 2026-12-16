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

from loopinv import m41, periodic, piecewise, quadratic, scheduling, stride, verify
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
PIECEWISE_PROFILES = {"schedule-fixed": PROFILES["schedule-fixed"],
                      "piecewise": "LoopInv (Piecewise Affine Invariants)"}
PERIODIC_PROFILES = {"piecewise": PIECEWISE_PROFILES["piecewise"],
                     "periodic": "LoopInv (Periodic Affine Invariants)"}
STRIDE_PROFILES = {"periodic": PERIODIC_PROFILES["periodic"],
                   "stride": "LoopInv (Stride-Aware Affine Invariants)"}
QUADRATIC_PROFILES = {"stride": STRIDE_PROFILES["stride"],
                      "quadratic": "LoopInv (Quadratic Trajectories and Feedback Bounds)"}
GUIDES = verify.GUIDES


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


def settings(suite, cases, *, compare_piecewise=False, compare_periodic=False, compare_stride=False,
             compare_quadratic=False):
    profiles = {k: v for k, v in PROFILES.items() if suite == "dev" or k != "plain"}
    extra = {}
    if compare_piecewise or compare_periodic or compare_stride or compare_quadratic:
        profiles = PIECEWISE_PROFILES
        extra.update(piecewise=dict(phases=piecewise.MAX_PHASES, branches=piecewise.MAX_BRANCHES,
                                    rounds=piecewise.MAX_ROUNDS, generation_ms=piecewise.GENERATION_MS))
    if compare_periodic or compare_stride or compare_quadratic:
        profiles = PERIODIC_PROFILES
        extra.update(periodic=dict(modulus=periodic.MAX_MODULUS, branches=periodic.MAX_BRANCHES,
                                   directions=periodic.MAX_DIRECTIONS, prefix=periodic.MAX_PREFIX, replay_prefix=True,
                                   rounds=periodic.MAX_ROUNDS, generation_ms=periodic.GENERATION_MS))
    if compare_stride or compare_quadratic:
        profiles = STRIDE_PROFILES
        extra.update(stride=dict(branches=stride.MAX_BRANCHES, arms=stride.MAX_ARMS, cells=stride.MAX_CELLS,
                                 atoms=stride.MAX_ATOMS, rounds=stride.StrideGuide.max_rounds,
                                 generation_ms=stride.GENERATION_MS))
    if compare_quadratic:
        profiles = QUADRATIC_PROFILES
        extra.update(quadratic=dict(phases=quadratic.MAX_PHASES, branches=quadratic.MAX_BRANCHES,
                                    variables=quadratic.MAX_VARIABLES, bits=quadratic.MAX_BITS,
                                    rounds=quadratic.MAX_ROUNDS, generation_ms=quadratic.GENERATION_MS))
    return dict(suite=suite, profiles=profiles, timeout_ms=TOTAL_MS, options=verify.OPTIONS, **extra,
                ice_ms=scheduling.proof_limit(TOTAL_MS),
                extension_ms=0 if extra else scheduling.proof_limit(TOTAL_MS),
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
    return {k: v for k, v in r.items() if k in FIELDS or k in GUIDES}


def evaluate(task):
    case, method = task
    started = monotonic()
    r = history_run.isolate("evaluation.scheduling", dict(spec=case["spec"], method=method), timeout=20)
    if r["status"] == "ERROR":
        r.update(elapsed_ms=round((monotonic()-started)*1000, 3), phase="error", via="error")
        print(case["suite"], case["name"], method, r["reason"], flush=True)
    else:
        for key in ("events", "trace", *GUIDES):
            if key in r:
                r[key] = json.dumps(r[key], separators=(",", ":")) if r[key] is not None else ""
    return dict(suite=case["suite"], case=case["name"], coefficient=case["coefficient"], method=method, **r)


def run(suite, output, workers, *, compare_piecewise=False, compare_periodic=False, compare_stride=False,
        compare_quadratic=False):
    cases = list(inputs(suite))
    config = settings(suite, cases, compare_piecewise=compare_piecewise, compare_periodic=compare_periodic,
                      compare_stride=compare_stride, compare_quadratic=compare_quadratic)
    methods = list(config["profiles"])
    tasks = [(c, methods[(i+j) % len(methods)]) for i, c in enumerate(cases) for j in range(len(methods))]
    root = output / suite
    root.mkdir(parents=True, exist_ok=True)
    source = Path(m41.__file__).parent
    config.update(python=platform.python_version(), z3=z3.get_version_string(), workers=workers,
                  source_sha256=pinned.fingerprint(source), runner_sha256=m41.digest(Path(__file__)))
    temp = root / "results.partial.csv"
    with temp.open("w", encoding="utf-8", newline="") as stream, ThreadPoolExecutor(workers) as pool:
        fields = FIELDS + tuple(k for k in GUIDES if k in config)
        writer = csv.DictWriter(stream, fieldnames=fields, lineterminator="\n")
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
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--piecewise", action="store_true", help="compare fixed interleaving with phase synthesis")
    modes.add_argument("--periodic", action="store_true", help="compare piecewise with periodic synthesis")
    modes.add_argument("--stride", action="store_true", help="compare periodic with stride-aware synthesis")
    modes.add_argument("--quadratic", action="store_true", help="compare stride with coupled-loop synthesis")
    parser.add_argument("--output-dir", type=Path)
    args = parser.parse_args()
    if args.worker:
        import resource
        resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
        print(json.dumps(solve(json.load(sys.stdin))))
    else:
        default = next((Path("build")/g for g in GUIDES if getattr(args, g)), ROOT)
        run(args.suite, args.output_dir or default, args.workers,
            compare_piecewise=args.piecewise, compare_periodic=args.periodic, compare_stride=args.stride,
            compare_quadratic=args.quadratic)
