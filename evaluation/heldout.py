"""Run the frozen verifier and three baselines, one fresh process per measurement."""

import argparse
import csv
import json
import platform
import sys
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from functools import partial
from pathlib import Path
from time import monotonic

from . import pinned

COMMIT = "c27b3f296ee2e2c5bfc9752b1b2d1b4c80145a0a"
SOURCE = "852201863bb89e4e8ab9c1125da82a7c86b67e67e570138b02c41587098e183d"
ROOT = Path(__file__).resolve().parents[1]
OUTPUT = Path("build/heldout")
METHODS = ("quadratic", "spacer", "golem", "ice-dt")
TIMEOUT = 10000
ROUNDS = 128
NEW = ("aeval", "synthetic")
REPEAT = ("extended-test", "holdout")
MANIFESTS = {
    "aeval/manifest.json": "70292bb39b10d10aec3d3fbd2a7e309bd917e1b2d663119ed179240a70ddf657",
    "synthetic-falsification/manifest.json": "c065ba804cb1229eab1f5c3cb7971ca78c1685f5e38e14dbc0f88365c0f98907",
    "b1/extended-test.json": "11429b0f5fdba1bde166559858b9080b51f9c2c04d0b04c95e7524f6797d4428",
    "b1/holdout.json": "dd2c5f95762c4c598cfc4a63e5071465e148c90086d302f79f75b928f090ee33",
}
FIELDS = ("suite", "case", "coefficient", "method", "status", "reason", "elapsed_ms",
          "rounds", "queries", "invariant", "trace", "details")


def inputs():
    from loopinv.m41 import digest
    from . import frozen, reachability, synthetic
    for path, want in MANIFESTS.items():
        if digest(ROOT / "benchmarks" / path) != want:
            raise ValueError(f"changed test manifest: {path}")
    cases = []
    for suite, group in (("aeval", reachability.load("aeval", "test.json")),
                         ("synthetic", synthetic.load_cases("test"))):
        for c in group:
            cases.append(dict(suite=suite, name=c["name"], family=c["family"], coefficient="", spec=c["spec"]))
    code, checks = frozen.inputs()
    cases.extend(dict(suite=c.split, name=c.name, family="", coefficient=c.coefficient, spec=c.spec) for c in code)
    if (Counter(c["suite"] for c in cases) != dict(zip(NEW + REPEAT, (36, 25, 45, 165)))
            or len({(c["suite"], c["name"], c["coefficient"]) for c in cases}) != len(cases)):
        raise ValueError("missing or duplicate test input")
    return cases, checks


def settings(cases):
    from loopinv import golem
    from . import scheduling
    config = scheduling.settings("heldout", cases, compare_quadratic=True)
    if (config["timeout_ms"], config["ice_ms"], config["options"]["max_rounds"]) != (TIMEOUT, 2000, ROUNDS):
        raise ValueError("frozen budget mismatch")
    config.update(commit=COMMIT, source_sha256=SOURCE, manifests=MANIFESTS, profiles={
        "quadratic": config["profiles"]["quadratic"],
        "spacer": dict(engine="z3.Fixedpoint/spacer"),
        "golem": dict(version=golem.VERSION, binary_sha256=golem.EXECUTABLE_SHA256,
                      engine="spacer", logic="QF_LIA", validate=True),
        "ice-dt": dict(algorithm="ICE-DT-penalty", max_rounds=ROUNDS, teacher_bounds=[2, 5, 10, None])})
    return config


def solve(spec, method):
    from loopinv import golem, ice_dt, spacer, verify
    from .reachability import parse
    loop = parse(spec)
    if method == "quadratic":
        return verify.solve(loop, method, timeout_ms=TIMEOUT)
    if method == "spacer":
        answer = spacer.check_safety(loop, TIMEOUT)
    elif method == "golem":
        answer = golem.solve(loop, golem.BINARY, "", None, TIMEOUT)
    elif method == "ice-dt":
        answer = ice_dt.solve(loop, "", None, TIMEOUT, ROUNDS)
    else:
        raise ValueError(method)
    return {k: v for k, v in vars(answer).items() if k in
            ("status", "reason", "elapsed_ms", "invariant", "rounds", "queries") and v is not None}


def worker(job):
    # Resolve imports before loading any evaluation code that depends on loopinv.
    import resource
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    package = Path(job["package"])
    sys.path.insert(0, str(package.parent))
    import loopinv
    if Path(loopinv.__file__).parent != package or pinned.fingerprint(package) != SOURCE:
        raise RuntimeError("unexpected solver package")
    print(json.dumps(solve(job["spec"], job["method"])))


def evaluate(task, *, package):
    from .history_run import isolate
    c, method = task
    start = monotonic()
    # Neither labels, case names, nor original/rewritten pairs are passed to solvers.
    r = isolate("evaluation.heldout", dict(spec=c["spec"], method=method, package=str(package)), timeout=20)
    if "elapsed_ms" not in r:
        if r["status"] != "ERROR":
            raise ValueError("missing timing")
        r.update(elapsed_ms=(monotonic()-start)*1000, phase="error", via="error")
    if r["elapsed_ms"] > TIMEOUT and r["status"] in ("PROVED", "VIOLATED"):
        r.update(status="UNKNOWN", reason="time budget exhausted", invariant="", trace=None, depth=None)
    r["elapsed_ms"] = round(r["elapsed_ms"], 3)
    trace = r.pop("trace", None)
    row = dict(suite=c["suite"], case=c["name"], coefficient=c["coefficient"], method=method,
               trace=json.dumps(trace, separators=(",", ":")) if trace else "")
    row.update({k: r.pop(k) for k in FIELDS if k in r})
    row["details"] = json.dumps(r, separators=(",", ":"))
    return row


def run(root, package, workers):
    import z3
    from loopinv import golem, m41, suites
    if Path(m41.__file__).parent != package:
        raise RuntimeError("parent did not load the frozen solver")
    golem.check_binary(golem.BINARY)
    cases, checks = inputs()
    config = settings(cases)
    root.mkdir(parents=True, exist_ok=True)
    suites.dump(root / "equivalence.json", checks)
    config.update(workers=workers, python=platform.python_version(), z3=z3.get_version_string(),
                  runner_sha256=m41.digest(Path(__file__)),
                  equivalence_sha256=m41.digest(root / "equivalence.json"))
    tasks = [(c, METHODS[(i+j) % len(METHODS)]) for i, c in enumerate(cases) for j in range(len(METHODS))]
    tmp = root / "results.partial.csv"
    with tmp.open("w", encoding="utf-8", newline="") as f, ThreadPoolExecutor(workers) as pool:
        writer = csv.DictWriter(f, fieldnames=FIELDS, lineterminator="\n")
        writer.writeheader()
        for i, row in enumerate(pool.map(partial(evaluate, package=package), tasks), 1):
            writer.writerow(row)
            if i % 40 == 0 or i == len(tasks):
                f.flush()
                print(f"{i}/{len(tasks)} {row['suite']} {row['case']}", flush=True)
    if pinned.fingerprint(package) != SOURCE or m41.digest(Path(__file__)) != config["runner_sha256"]:
        raise RuntimeError("experiment changed during measurement")
    tmp.replace(root / "results.csv")
    suites.dump(root / "config.json", dict(**config, csv_sha256=m41.digest(root / "results.csv")))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--worker", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--workers", type=int, default=8)
    parser.add_argument("--output-dir", type=Path, default=OUTPUT)
    args = parser.parse_args()
    if args.worker:
        worker(json.load(sys.stdin))
    else:
        with pinned.package(commit=COMMIT, source_sha256=SOURCE) as folder:
            (folder.parent / "benchmarks").symlink_to(ROOT / "benchmarks", target_is_directory=True)
            sys.path.insert(0, str(folder.parent))
            run(args.output_dir, folder, args.workers)
