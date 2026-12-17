"""Compare guarded disjunctions and counterexample-ranked directions to frozen pair ICE."""

from __future__ import annotations

import argparse
import csv
import json
import os
from concurrent.futures import ThreadPoolExecutor
from functools import partial
from pathlib import Path

from . import chc26, chc_baseline as base, chc_layers as bench, chc_portfolio as prev, chc_report, pinned

COMMIT = "de2ebdd58b3ac7ece98c786e91e5692cc0a33840"
SOURCE = "b3e6f8076d98eb26c373220f8af64c9d7c71108bcdb68ad8d47ffa9f6bf07ee1"
METHODS = ("arithmetic-or", "guarded-or", "ranked-or")
OUT = bench.ROOT / "build/chc26/ranked"
ARCHIVE = bench.ROOT / "benchmarks/chc26/ranked"


def snapshot(method):
    if method == METHODS[0]:
        return pinned.package(commit=COMMIT, source_sha256=SOURCE)
    return bench.snapshot(method)


def settings(method, package, workers):
    config = prev.settings(method, package, workers)
    config.update(runner_sha256=base.sha(Path(__file__)), settings_sha256=base.sha(Path(prev.__file__)))
    return config


def run(root, methods, workers, resume=False):
    if not 1 <= workers <= os.cpu_count() or not methods or not set(methods) <= set(METHODS):
        raise ValueError("invalid worker count or profile")
    inputs = sorted(chc26.load_dev())
    if len(inputs) != 805 or len({h for h, _ in inputs}) != 805:
        raise ValueError("development set changed")
    root.mkdir(parents=True, exist_ok=True)
    for method in methods:
        with snapshot(method) as package:
            config = settings(method, package, workers)
            info, out = root/(method+".json"), root/(method+".csv")
            done = 0
            if resume and info.exists():
                if json.loads(info.read_text()) != config:
                    raise ValueError("cannot mix solver versions or run settings")
                if out.exists() and out.stat().st_size:
                    for row in chc_report.read_table(out, bench.FIELDS):
                        if (done == len(inputs) or (row["sha256"], row["method"]) != (inputs[done][0], method)
                                or row["status"] not in chc_report.STATES):
                            raise ValueError("invalid partial results")
                        done += 1
            elif info.exists() or out.exists():
                raise FileExistsError("choose a new folder or use --resume")
            else:
                info.write_text(json.dumps(config, indent=2)+"\n")
            job = partial(bench.evaluate, method=method, package=package)
            with out.open("a", newline="") as f, ThreadPoolExecutor(workers) as pool:
                writer = csv.DictWriter(f, bench.FIELDS, lineterminator="\n")
                if not f.tell():
                    writer.writeheader()
                for i, row in enumerate(pool.map(job, inputs[done:]), done+1):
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
