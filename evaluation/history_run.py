"""Collect one immutable ICE history per development input in a fresh process."""

from __future__ import annotations

import argparse
import json
import platform
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from functools import partial
from pathlib import Path

import z3

from loopinv import m41
from loopinv.history import Snapshot
from loopinv.suites import dump
from loopinv.synthesis import synthesize
from loopinv.verify import OPTIONS, summarize
from . import reachability, synthetic

ROOT = Path("build/guidance")
ICE_MS = 2000
TOTAL_MS = 10000


def inputs():
    for suite in ("synthetic", "deep", "aeval"):
        cases = synthetic.load_cases("dev") if suite == "synthetic" else reachability.load(suite)
        for c in cases:
            yield dict(suite=suite, name=c["name"], spec=c["spec"])


def isolate(module, job, timeout):
    try:
        child = subprocess.run([sys.executable, "-B", "-X", "faulthandler", "-m", module, "--worker"],
                               input=json.dumps(job), text=True, capture_output=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        return dict(status="ERROR", reason="process watchdog expired")
    if child.returncode == 0:
        return json.loads(child.stdout)
    # A native crash cannot strand the pool or count as UNKNOWN. Surface Python errors.
    if child.returncode > 0:
        raise RuntimeError(child.stderr[-1600:])
    reason = "Z3_optimize_check" if "Z3_optimize_check" in child.stderr else "native solver"
    return dict(status="ERROR", reason=f"{reason} exited with {child.returncode}")


def collect(job):
    loop = reachability.parse(job["spec"])
    result = synthesize(loop, **OPTIONS, timeout_ms=ICE_MS, recover_traces=True)
    return dict(**summarize(loop, result), snapshot=Snapshot.capture(loop, result.history).export())


def run(root, workers):
    cases = list(inputs())
    records = {}
    worker = partial(isolate, "evaluation.history_run", timeout=15)
    with ThreadPoolExecutor(workers) as pool:
        for c, outcome in zip(cases, pool.map(worker, cases), strict=True):
            key = c["suite"] + "/" + c["name"]
            if outcome["status"] == "ERROR":
                print(key, outcome, flush=True)
            records[key] = outcome
    dump(root / "histories.json", records)
    dump(root / "collection.json", dict(ice_ms=ICE_MS, options=OPTIONS, workers=workers,
         python=platform.python_version(), z3=z3.get_version_string(),
         source_sha256={name: m41.digest(Path(m41.__file__).with_name(name)) for name in
                        ("synthesis.py", "trace.py", "graph.py", "history.py", "adaptive.py", "linear.py")},
         histories_sha256=m41.digest(root / "histories.json")))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--worker", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--workers", type=int, default=8)
    parser.add_argument("--output-dir", type=Path, default=ROOT)
    args = parser.parse_args()
    if args.worker:
        import resource
        resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
        print(json.dumps(collect(json.load(sys.stdin))))
    else:
        run(args.output_dir, args.workers)
