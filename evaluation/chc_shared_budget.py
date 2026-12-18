"""Compare frozen A, frontend alone, frozen B and shared-budget on development inputs."""

from __future__ import annotations

import argparse
import csv
import json
import os
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from pathlib import Path

from . import chc26, chc_baseline as base, chc_layers as bench, pinned
from . import chc_portfolio
from .chc_prefix_budget import A, B, A_COMMIT, A_SOURCE
from .chc_relation_cert import completed

F, C = "frontend-only", "shared-budget"
METHODS = A, F, B, C
B_COMMIT = "1e9e8fef47e3e2326d3fdfc6a63255b60b2998a0"
B_SOURCE = "59f81e2fb4cc0244de658c9d7b10e4482a897af5659a7f85cf3dbeadc62a89ea"
STRATEGY = {A:A, F:A, B:B, C:C}
OUT = bench.ROOT / "build/chc26/shared-budget"
ARCHIVE = bench.ROOT / "benchmarks/chc26/shared-budget"
WORKERS = 8


@contextmanager
def packages():
    with (pinned.package(commit=A_COMMIT, source_sha256=A_SOURCE) as original,
          pinned.package(commit=B_COMMIT, source_sha256=B_SOURCE) as frontend,
          bench.snapshot(C) as new):
        yield {A:original, F:frontend, B:frontend, C:new}


def evaluate(item, method, pkgs):
    # F runs the original A policy in B's exact frontend snapshot.
    row = bench.evaluate(item, method=STRATEGY[method], package=pkgs[method])
    return dict(row, method=method)


def schedule(inputs):
    for i, (digest, raw) in enumerate(inputs):
        start = i % len(METHODS)
        for method in METHODS[start:]+METHODS[:start]:
            yield digest, raw, method


def config(pkgs, workers):
    settings = {}
    for m in METHODS:
        cfg = chc_portfolio.settings(m, pkgs[m], workers)
        cfg.update(strategy=STRATEGY[m], settings_sha256=base.sha(Path(chc_portfolio.__file__)),
                   runner_sha256=base.sha(Path(__file__)), order="rotate-by-input")
        settings[m] = cfg
    return settings


def run(root, workers, resume=False):
    if not 1 <= workers <= os.cpu_count():
        raise ValueError("invalid worker count")
    csv.field_size_limit(4 << 20)
    inputs = sorted(chc26.load_dev())
    if len(inputs) != 805 or len({h for h,_ in inputs}) != 805:
        raise ValueError("unexpected development cohort")
    jobs = list(schedule(inputs))
    root.mkdir(parents=True,exist_ok=True)
    info, out = root/"settings.json", root/"runs.csv"
    with packages() as pkgs:
        settings = config(pkgs,workers)
        done = 0
        if resume and info.exists():
            if json.loads(info.read_text()) != settings:
                raise ValueError("cannot mix versions or budgets")
            if out.exists() and out.stat().st_size:
                done = completed(out,jobs)
        elif info.exists() or out.exists():
            raise FileExistsError("choose a new folder or use --resume")
        else:
            info.write_text(json.dumps(settings,indent=2)+"\n")

        def job(item):
            h,raw,method = item
            return evaluate((h,raw),method,pkgs)

        with out.open("a",newline="") as f, ThreadPoolExecutor(workers) as pool:
            writer = csv.DictWriter(f,bench.FIELDS,lineterminator="\n")
            if not f.tell():
                writer.writeheader()
            for n,row in enumerate(pool.map(job,jobs[done:]),done+1):
                writer.writerow(row)
                f.flush()
                if n % 200 == 0 or n == len(jobs):
                    print(f"{n//4}/805 complete blocks",flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output",type=Path,default=OUT)
    parser.add_argument("--workers",type=int,default=WORKERS)
    parser.add_argument("--resume",action="store_true")
    args = parser.parse_args()
    run(args.output,args.workers,args.resume)
