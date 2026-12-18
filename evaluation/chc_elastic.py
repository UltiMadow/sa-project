"""Paired, CPU-pinned evaluation of elastic ICE on the CHC development set."""

from __future__ import annotations

import argparse
import csv
import json
import os
from concurrent.futures import ProcessPoolExecutor
from multiprocessing import get_context
from pathlib import Path
import resource
import sys
import tempfile

from . import chc26, chc_baseline as base, chc_layers as bench, chc_portfolio, pinned
from .chc_shared_budget import A, A_COMMIT, A_SOURCE, ARCHIVE as PRIOR
from .chc_search_traces import fluctuates

D = "elastic-refinement"
METHODS = A, D
TRIALS = 10
EXTRA = 3
FIELDS = (*bench.FIELDS, "cpu", "cpu_ms", "trial", "details")
OUT = bench.ROOT/"build/chc26/elastic"
ARCHIVE = bench.ROOT/"benchmarks/chc26/elastic"
WORKER = Path(__file__).with_name("chc_elastic_worker.py")


def history():
    with (PRIOR/"comparison.csv").open() as f:
        rows = list(csv.DictReader(f))
    prior = {r["sha256"]:r for r in rows}
    focus = {h for h,r in prior.items() if fluctuates(r)}
    if len(prior) != 805 or len(rows) != 805 or len(focus) != 7:
        raise ValueError("unexpected archived cohort")
    return prior,focus


def order(ids, trial):
    for i,h in enumerate(sorted(ids)):
        yield h, trial, METHODS[::-1] if (i+trial)%2 else METHODS


def changes(prior, focus, main):
    return {r["sha256"] for r in main if r["status"] != prior[r["sha256"]][A]} - focus


def affinity(allowed, workers):
    cpus = sorted(allowed)
    if not 1 <= workers <= len(cpus):
        raise ValueError("invalid number of CPU slots")
    return [cpus[i*len(cpus)//workers] for i in range(workers)]


def pin(queue):
    os.sched_setaffinity(0, {queue.get(timeout=30)})


def cpu_seconds():
    usage = resource.getrusage(resource.RUSAGE_CHILDREN)
    return usage.ru_utime + usage.ru_stime


def solve_one(item, package, method, trial):
    h,raw = item
    cpu, = os.sched_getaffinity(0)
    with tempfile.TemporaryDirectory(prefix="elastic-") as tmp:
        path = Path(tmp)/"input.smt2"
        path.write_bytes(raw)
        cmd = ["prlimit", "--core=0", f"--as={base.LIMIT_AS}", "--", sys.executable,
               "-I", "-B", WORKER, method, package, path, str(base.LIMIT_MS)]
        start = cpu_seconds()
        row = base.measure(cmd,"quadratic",tmp)
        used = round(1000*(cpu_seconds()-start),3)
    if row["status"] not in ("PROVED","VIOLATED","TIMEOUT","UNKNOWN"):
        raise RuntimeError(f'{h} {method}: {row["reason"]}')
    row["method"] = method
    row["reason"] = row["reason"].replace(str(package.parent),"<snapshot>").replace(str(bench.ROOT),"<project>")
    return dict(sha256=h, **row, cpu=cpu, cpu_ms=used, trial=trial)


def pair(job):
    h,raw,trial,methods,pkgs = job
    return [solve_one((h,raw),pkgs[m],m,trial) for m in methods]


def config(pkgs, cpus):
    return dict(methods={m:chc_portfolio.settings(m,p,len(cpus)) for m,p in pkgs.items()},
                cpus=cpus, trials=TRIALS, extra=EXTRA, order="same-cpu-alternating",
                frozen=A_COMMIT, runner=base.sha(Path(__file__)), worker=base.sha(WORKER),
                prior=base.sha(PRIOR/"comparison.csv"))


def batch(path, plan, raw, pkgs, pool, resume):
    plan = list(plan)
    done = []
    if path.exists():
        if not resume:
            raise FileExistsError(path)
        with path.open() as f:
            reader = csv.DictReader(f)
            if tuple(reader.fieldnames or ()) != FIELDS:
                raise ValueError("wrong columns")
            done = list(reader)
        expected = [(h,t,m) for h,t,methods in plan for m in methods]
        if len(done)%2 or [(r["sha256"],int(r["trial"]),r["method"]) for r in done] != expected[:len(done)]:
            raise ValueError("not a complete prefix of pairs")
    with path.open("a",newline="") as f:
        writer = csv.DictWriter(f,FIELDS,lineterminator="\n")
        if not f.tell():
            writer.writeheader()
        jobs = [(h,raw[h],t,methods,pkgs) for h,t,methods in plan[len(done)//2:]]
        for results in pool.map(pair,jobs):
            writer.writerows(results)
            f.flush()
            done.extend(results)
            if len(done)%100 == 0 or len(done) == 2*len(plan):
                print(path.name,len(done)//2,"/",len(plan),"pairs",flush=True)
    return done


def run(root, workers, resume):
    csv.field_size_limit(4<<20)
    prior,focus = history()
    dev = dict(chc26.load_dev())
    if dev.keys() != prior.keys():
        raise ValueError("development input mismatch")
    cpus = affinity(os.sched_getaffinity(0), workers)
    root.mkdir(parents=True,exist_ok=True)
    info = root/"settings.json"
    ctx = get_context("spawn")
    queue = ctx.Queue()
    for cpu in cpus:
        queue.put(cpu)
    with (pinned.package(commit=A_COMMIT,source_sha256=A_SOURCE) as frozen,
          bench.snapshot(D) as current,
          ProcessPoolExecutor(workers,mp_context=ctx,initializer=pin,initargs=(queue,)) as pool):
        pkgs = {A:frozen,D:current}
        settings = config(pkgs,cpus)
        if info.exists():
            if not resume or json.loads(info.read_text()) != settings:
                raise ValueError("choose a fresh directory or resume identical code and resources")
        elif any(root.iterdir()):
            raise ValueError("missing settings in nonempty directory")
        else:
            info.write_text(json.dumps(settings,indent=2)+"\n")
        main = batch(root/"runs.csv",order(dev,0),dev,pkgs,pool,resume)
        more = changes(prior,focus,main)
        print("Repeated inputs:",len(focus),"focus and",len(more),"other changes",flush=True)
        repeats = (job for i in range(1,TRIALS+1) for job in order(focus,i))
        batch(root/"checks.csv",repeats,dev,pkgs,pool,resume)
        extra = (job for i in range(1,EXTRA+1) for job in order(more,i))
        batch(root/"extra.csv",extra,dev,pkgs,pool,resume)
    queue.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output",type=Path,default=OUT)
    parser.add_argument("--workers",type=int,default=8)
    parser.add_argument("--resume", action="store_true")
    args = parser.parse_args()
    run(args.output,args.workers,args.resume)
