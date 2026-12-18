"""CPU-paired comparison of frozen elastic ICE and local certificate caching."""

from __future__ import annotations

import argparse
from concurrent.futures import ProcessPoolExecutor
import csv
import json
from multiprocessing import get_context
import os
from pathlib import Path

from . import chc26, chc_baseline as base, chc_elastic as pairs, chc_netbsd as netbsd, pinned

D = pairs.D
E = "cached-certificate"
METHODS = (D, E)
ARCHIVE = pairs.ARCHIVE.parent/"cached"
OUT = pairs.OUT.parent/"cached-dev"
SLOT_TRIALS = 4


def history():
    with (pairs.ARCHIVE/"comparison.csv").open() as f:
        rows = list(csv.DictReader(f))
    prior = {r["sha256"]:r for r in rows}
    focus = {h for h,r in prior.items() if r["focus"]=="1"}
    if (len(rows)!=805 or len(prior)!=805 or len(focus)!=7 or netbsd.TARGET not in focus
            or prior[netbsd.TARGET]["input"]!=netbsd.NAME):
        raise ValueError("wrong development cohort")
    return prior,focus


def order(ids, trials):
    for trial in trials:
        for i,h in enumerate(sorted(ids)):
            yield h,trial,METHODS[::-1] if (i+trial)%2 else METHODS


def changes(prior, focus, main):
    # Repeat all changes relative to the previous D, including same-batch losses.
    return {r["sha256"] for r in main if r["status"]!=prior[r["sha256"]][D]} - focus


def slot_order(cpus):
    for trial in range(1,SLOT_TRIALS+1):
        yield [(cpu,trial,METHODS[::-1] if (i+trial)%2 else METHODS)
               for i,cpu in enumerate(cpus)]


def slot_job(job):
    cpu,method,trial,raw,package = job
    os.sched_setaffinity(0,{cpu})
    return pairs.solve_one((netbsd.TARGET,raw),package,method,trial)


def slots(path, cpus, raw, pkgs, resume):
    # Start both versions in balanced waves. Swap CPUs only after every
    # solver from the previous wave has finished.
    plan = list(slot_order(cpus))
    done = []
    if path.exists():
        if not resume:
            raise FileExistsError(path)
        with path.open() as f:
            reader = csv.DictReader(f)
            if tuple(reader.fieldnames or ())!=pairs.FIELDS:
                raise ValueError("unexpected slot columns")
            for row in reader:
                if row["sha256"]!=netbsd.TARGET:
                    raise ValueError("wrong diagnostic input")
                done.append((int(row["cpu"]),int(row["trial"]),row["method"]))
        expected = [(c,t,m) for batch in plan for c,t,ms in batch for m in ms]
        if len(done)%(2*len(cpus)) or done!=expected[:len(done)]:
            raise ValueError("incomplete diagnostic batch")
    if len(done)==2*len(cpus)*SLOT_TRIALS:
        return
    with (ProcessPoolExecutor(len(cpus),mp_context=get_context("spawn")) as pool,
          path.open("a",newline="") as f):
        writer = csv.DictWriter(f,pairs.FIELDS,lineterminator="\n")
        if not f.tell():
            writer.writeheader()
        for batch in plan[len(done)//(2*len(cpus)):]:
            waves = []
            for i in range(2):
                jobs = [(cpu,ms[i],t,raw,pkgs[ms[i]]) for cpu,t,ms in batch]
                waves.append(list(pool.map(slot_job,jobs)))
            for pair in zip(*waves,strict=True):
                writer.writerows(pair)
            f.flush()
            print(path.name,"batch",batch[0][1],flush=True)


def metadata(cpus, load):
    return dict(cpus=cpus,load=load,frozen=netbsd.COMMIT,focus_trials=pairs.TRIALS,
                extra_trials=pairs.EXTRA,slot_trials=SLOT_TRIALS,netbsd=netbsd.TARGET,
                runner=base.sha(Path(__file__)),pair_runner=base.sha(Path(pairs.__file__)),
                worker=base.sha(pairs.WORKER),prior=base.sha(pairs.ARCHIVE/"comparison.csv"))


def run(root, workers, pressure, resume):
    csv.field_size_limit(4<<20)
    prior,focus = history()
    dev = dict(chc26.load_dev())
    if dev.keys()!=prior.keys():
        raise ValueError("development input mismatch")
    allowed = os.sched_getaffinity(0)
    cpus = pairs.affinity(allowed,workers)
    load = pairs.affinity(allowed,pressure)
    root.mkdir(parents=True,exist_ok=True)
    info = root/"settings.json"
    with (pinned.package(commit=netbsd.COMMIT,source_sha256=netbsd.SOURCE) as frozen,
          pairs.bench.snapshot(E) as current):
        pkgs = {D:frozen,E:current}
        cfg = metadata(cpus,load)
        cfg["methods"] = {m:pairs.chc_portfolio.settings(m,p,len(cpus)) for m,p in pkgs.items()}
        if info.exists():
            if not resume or json.loads(info.read_text())!=cfg:
                raise ValueError("use a fresh folder or resume identical settings")
        elif any(root.iterdir()):
            raise ValueError("missing settings")
        else:
            info.write_text(json.dumps(cfg,indent=2)+"\n")
        ctx = get_context("spawn")
        queue = ctx.Queue()
        for cpu in cpus:
            queue.put(cpu)
        with ProcessPoolExecutor(workers,mp_context=ctx,initializer=pairs.pin,initargs=(queue,)) as pool:
            def batch(name, ids, trials):
                return pairs.batch(root/name,order(ids,trials),dev,pkgs,pool,resume)
            main = batch("runs.csv",dev,[0])
            other = changes(prior,focus,main)
            print("Follow up",len(focus),"focus and",len(other),"other changes",flush=True)
            batch("checks.csv",focus,range(1,pairs.TRIALS+1))
            batch("extra.csv",other,range(1,pairs.EXTRA+1))
        queue.close()
        for name,group in (("slots.csv",cpus),("loaded.csv",load)):
            slots(root/name,group,dev[netbsd.TARGET],pkgs,resume)


if __name__=="__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output",type=Path,default=OUT)
    parser.add_argument("--workers",type=int,default=8)
    parser.add_argument("--pressure",type=int,default=16)
    parser.add_argument("--resume",action="store_true")
    args = parser.parse_args()
    run(args.output,args.workers,args.pressure,args.resume)
