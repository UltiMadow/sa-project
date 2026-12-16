"""Sensitivity run for ICE-DT with the same wall time and no round cap."""

import argparse
import csv
import json
import platform
import sys
from concurrent.futures import ThreadPoolExecutor
from functools import partial
from pathlib import Path

from . import heldout as run, pinned


def worker(job):
    import resource
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    folder = Path(job["package"])
    sys.path.insert(0, str(folder.parent))
    from loopinv import ice_dt
    from .reachability import parse
    if Path(ice_dt.__file__).parent != folder or pinned.fingerprint(folder) != run.SOURCE:
        raise RuntimeError("unexpected ICE-DT solver package")
    result = ice_dt.solve(parse(job["spec"]), "", None, run.TIMEOUT, None)
    print(json.dumps({k: getattr(result, k) for k in
                      ("status", "reason", "elapsed_ms", "rounds", "queries", "invariant")}))


def evaluate(c, *, package):
    from .history_run import isolate
    r = isolate("evaluation.heldout_ice", dict(spec=c["spec"], package=str(package)), timeout=20)
    if r["status"] == "ERROR":
        raise RuntimeError(r["reason"])
    if r["elapsed_ms"] > run.TIMEOUT and r["status"] == "PROVED":
        r.update(status="UNKNOWN", reason="time budget exhausted", invariant="")
    r["elapsed_ms"] = round(r["elapsed_ms"], 3)
    return dict(suite=c["suite"], case=c["name"], coefficient=c["coefficient"],
                method="ice-dt", trace="", details="{}", **r)


def measure(root, package, workers):
    import z3
    from loopinv import m41, suites
    cases, _ = run.inputs()
    config = run.settings(cases)
    if (root / "config.json").exists():
        main = json.loads((root / "config.json").read_text(encoding="utf-8"))
        if any(main[k] != v for k, v in json.loads(json.dumps(config)).items()):
            raise ValueError("different primary experiment")
    root.mkdir(parents=True, exist_ok=True)
    temporary = root / "ice-time.partial.csv"
    with temporary.open("w", encoding="utf-8", newline="") as stream, ThreadPoolExecutor(workers) as pool:
        writer = csv.DictWriter(stream, fieldnames=run.FIELDS, lineterminator="\n")
        writer.writeheader()
        for i, row in enumerate(pool.map(partial(evaluate, package=package), cases), 1):
            writer.writerow(row)
            if i % 30 == 0 or i == len(cases):
                stream.flush()
                print(f"ICE-DT time only {i}/{len(cases)}", flush=True)
    if pinned.fingerprint(package) != run.SOURCE:
        raise RuntimeError("solver package changed")
    temporary.replace(root / "ice-time.csv")
    suites.dump(root / "ice-time.json", dict(commit=run.COMMIT, source_sha256=run.SOURCE, workers=workers,
                timeout_ms=run.TIMEOUT, profile=dict(config["profiles"]["ice-dt"], max_rounds=None),
                python=platform.python_version(), z3=z3.get_version_string(),
                inputs_sha256=config["inputs_sha256"], runner_sha256=m41.digest(Path(__file__)),
                csv_sha256=m41.digest(root / "ice-time.csv")))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--worker", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--workers", type=int, default=8)
    parser.add_argument("--output-dir", type=Path, default=run.OUTPUT)
    args = parser.parse_args()
    if args.worker:
        worker(json.load(sys.stdin))
    else:
        with pinned.package(commit=run.COMMIT, source_sha256=run.SOURCE) as folder:
            (folder.parent / "benchmarks").symlink_to(run.ROOT / "benchmarks", target_is_directory=True)
            sys.path.insert(0, str(folder.parent))
            measure(args.output_dir, folder, args.workers)
