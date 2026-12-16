"""Freeze and compare candidate routing and proof/refutation scheduling on development CHCs."""

from __future__ import annotations

import argparse
import csv
import json
import os
import platform
from concurrent.futures import ThreadPoolExecutor
from functools import partial
from pathlib import Path

from . import chc26, chc_baseline as base, chc_layers as bench, pinned

COMMIT = "153fe576618abda1f95ffea6d8ad9f4babe27709"
SOURCE = "87a7b263cd6c94f94cb81ddf411f36d0957632a6380dcf8166c75090dfdfcf78"
METHODS = ("layered", "hybrid-pool", "probe-first")
OUT = bench.ROOT / "build/chc26/portfolio"
ARCHIVE = bench.ROOT / "benchmarks/chc26/portfolio"


def snapshot(method):
    if method == METHODS[0]:
        return pinned.package(commit=COMMIT, source_sha256=SOURCE)
    return bench.snapshot(method)


def settings(method, package, workers):
    import z3
    import sys
    return dict(method=method, solver_sha256=pinned.fingerprint(package),
                runner_sha256=base.sha(Path(__file__)), worker_sha256=base.sha(Path(bench.__file__)),
                timer_sha256=base.sha(Path(base.__file__)), dev_sha256=chc26.PARTITIONS["dev"],
                upstream=chc26.src.REVISION, timeout_ms=base.LIMIT_MS, address_space=base.LIMIT_AS,
                workers=workers, cpus=os.cpu_count(), python=platform.python_version(),
                system=platform.platform(), z3=z3.get_version_string(),
                z3_sha256=base.sha(Path(sys.executable).parent/"z3"))


def run(root, methods, workers, resume=False):
    inputs = sorted(chc26.load_dev())
    if len(inputs) != 805 or len({h for h, _ in inputs}) != 805:
        raise ValueError("development set changed")
    if not 1 <= workers <= os.cpu_count() or not set(methods) <= set(METHODS):
        raise ValueError("invalid worker count or profile")
    root.mkdir(parents=True, exist_ok=True)
    for method in methods:
        with snapshot(method) as package:
            config = settings(method, package, workers)
            info = root / (method + ".json")
            results = root / (method + ".csv")
            done = 0
            if resume and info.exists():
                if json.loads(info.read_text()) != config:
                    raise ValueError("cannot resume with a different configuration")
                if results.exists() and results.stat().st_size:
                    from .chc_report import read_table
                    for row in read_table(results, bench.FIELDS):
                        if (row["sha256"], row["method"]) != (inputs[done][0], method) or not row["status"]:
                            raise ValueError("invalid partial results")
                        done += 1
            elif info.exists() or results.exists():
                raise FileExistsError("choose a new folder or use --resume")
            else:
                info.write_text(json.dumps(config, indent=2)+"\n")
            task = partial(bench.evaluate, method=method, package=package)
            with results.open("a", newline="") as f, ThreadPoolExecutor(workers) as pool:
                writer = csv.DictWriter(f, bench.FIELDS, lineterminator="\n")
                if not f.tell():
                    writer.writeheader()
                for i, row in enumerate(pool.map(task, inputs[done:]), done+1):
                    writer.writerow(row)
                    f.flush()
                    if i % 100 == 0 or i == len(inputs):
                        print(method, i, "/", len(inputs), flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--methods", choices=METHODS, nargs="+", default=METHODS)
    parser.add_argument("--workers", type=int, default=14)
    parser.add_argument("--output", type=Path, default=OUT)
    parser.add_argument("--resume", action="store_true")
    args = parser.parse_args()
    run(args.output, args.methods, args.workers, args.resume)
