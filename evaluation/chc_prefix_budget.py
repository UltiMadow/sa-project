"""Interleaved reserved-or, relation-cert and prefix-budget on all 805 development inputs, in rotating order."""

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
from .chc_reserve_gap import COMMIT, SOURCE
from .chc_relation_cert import completed

METHODS = E, A, B = ("reserved-or","relation-cert","prefix-budget")
A_COMMIT = "c9f41efe5aeda7a50cbd0e0845975d65d0a123e7"
A_SOURCE = "35b033afdeb5469f3ea3c94e482fd75bd2bc1b453c6c95795468fc664a99f5a4"
OUT = bench.ROOT / "build/chc26/prefix-budget"
ARCHIVE = bench.ROOT / "benchmarks/chc26/prefix-budget"
WORKERS = 8


@contextmanager
def packages():
    with (pinned.package(commit=COMMIT, source_sha256=SOURCE) as frozen,
          pinned.package(commit=A_COMMIT, source_sha256=A_SOURCE) as previous,
          bench.snapshot(B) as new):
        yield {E:frozen, A:previous, B:new}


def schedule(inputs):
    for i, (digest, raw) in enumerate(inputs):
        start = i % len(METHODS)
        for method in METHODS[start:]+METHODS[:start]:
            yield digest, raw, method


def config(pkgs, workers):
    settings = {}
    for m in METHODS:
        cfg = chc_portfolio.settings(m, pkgs[m], workers)
        cfg.update(settings_sha256=base.sha(Path(chc_portfolio.__file__)),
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
            return bench.evaluate((h,raw),method=method,package=pkgs[method])

        with out.open("a",newline="") as f, ThreadPoolExecutor(workers) as pool:
            writer = csv.DictWriter(f,bench.FIELDS,lineterminator="\n")
            if not f.tell():
                writer.writeheader()
            for n,row in enumerate(pool.map(job,jobs[done:]),done+1):
                writer.writerow(row)
                f.flush()
                if n % 150 == 0 or n == len(jobs):
                    print(f"{n//3}/805 complete triples",flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output",type=Path,default=OUT)
    parser.add_argument("--workers",type=int,default=WORKERS)
    parser.add_argument("--resume",action="store_true")
    args = parser.parse_args()
    run(args.output,args.workers,args.resume)
