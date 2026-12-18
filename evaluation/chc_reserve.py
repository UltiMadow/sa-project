"""Interleaved C, D and E on all 805 development inputs, in rotating order."""

from __future__ import annotations

import argparse
import csv
import json
import os
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from pathlib import Path

from . import chc26, chc_baseline as base, chc_layers as bench, chc_report as old, pinned
from . import chc_portfolio, chc_refinement_report as prior

COMMIT = "5b0b4b63246263df750eac7a3ff7526d1f2fe474"
SOURCE = "e12c5f1879156a980c85d8526afc5fc5f7684d651f426f1e13e5111e7de093c4"
METHODS = C, D, E = (prior.C, prior.D, "reserved-or")
OUT = bench.ROOT / "build/chc26/reserve"
ARCHIVE = bench.ROOT / "benchmarks/chc26/reserve"
WORKERS = 12


@contextmanager
def packages():
    with pinned.package(commit=COMMIT, source_sha256=SOURCE) as frozen, bench.snapshot(E) as new:
        yield {C:frozen, D:frozen, E:new}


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


def completed(path, jobs):
    done = 0
    for row in old.read_table(path, bench.FIELDS):
        if (done >= len(jobs) or row["status"] not in old.STATES or
                (row["sha256"],row["method"]) != (jobs[done][0],jobs[done][2])):
            raise ValueError("incorrect partial results")
        done += 1
    return done


def run(root, workers, resume=False):
    if not 1 <= workers <= os.cpu_count():
        raise ValueError("invalid worker count")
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
