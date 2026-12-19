"""E3/E4 comparison on the CHC development set and CPU-paired HOLA/31 and NetBSD repeats."""

import argparse
from concurrent.futures import ProcessPoolExecutor
import csv
import json
from multiprocessing import get_context
import os
from pathlib import Path

from . import chc_incremental as prior
from .chc_incremental import HOLA,base,pairs,pinned,chc26
from .chc_netbsd import TARGET as NETBSD, NAME as NET_NAME

E3 = prior.E3
E4 = "incremental-local"
METHODS = E3,E4
COMMIT = "dbe938f56f117dda8605a8d71d03d38022dbc132"
SOURCE = "4c1be887b13c387c4aa8d5d38e0a6c50935269c7ff35bfcc57dd5f2adab53bb1"
OUT = prior.OUT.parent/"local"
ARCHIVE = prior.ARCHIVE.parent/"local"
TRIALS = 4


def history():
    with (prior.ARCHIVE/"comparison.csv").open() as f:
        rows = list(csv.DictReader(f))
    data = {r["sha256"]:r for r in rows}
    focus = {h for h,r in data.items() if r["focus"]=="1"}
    if (len(data)!=805 or len(rows)!=805 or len(focus)!=7 or HOLA not in focus
            or NETBSD not in focus or data[NETBSD]["input"]!=NET_NAME
            or data[HOLA]["input"]!="eldarica-misc/LIA/HOLA/31.c_000.smt2"):
        raise ValueError("unexpected development cohort")
    return data,focus


def order(ids,trials):
    for t in trials:
        for i,h in enumerate(sorted(ids)):
            yield h,t,METHODS[::-1] if (i+t)%2 else METHODS


def changes(previous,focus,main):
    return {r["sha256"] for r in main if r["status"]!=previous[r["sha256"]][E3]}-focus


def waves(cpus):
    for t in range(1,TRIALS+1):
        yield [(cpu,t,METHODS[::-1] if (i+t)%2 else METHODS) for i,cpu in enumerate(cpus)]


def job(item):
    cpu,t,m,h,raw,package = item
    os.sched_setaffinity(0,{cpu})
    if os.sched_getaffinity(0)!={cpu}:
        raise ValueError("unexpected CPU")
    return pairs.solve_one((h,raw),package,m,t)


def slots(path,cpus,h,raw,pkgs,resume):
    plan = list(waves(cpus))
    done = []
    if path.exists():
        if not resume:
            raise FileExistsError(path)
        expected = [(cpu,t,m) for batch in plan for cpu,t,ms in batch for m in ms]
        with path.open() as f:
            reader = csv.DictReader(f)
            if tuple(reader.fieldnames or ())!=pairs.FIELDS:
                raise ValueError("invalid slot columns")
            for v in reader:
                if v["sha256"]!=h:
                    raise ValueError("wrong diagnostic input")
                done.append((int(v["cpu"]),int(v["trial"]),v["method"]))
        if len(done)%(2*len(cpus)) or done!=expected[:len(done)]:
            raise ValueError("incomplete or reordered batch")
    with (ProcessPoolExecutor(len(cpus),mp_context=get_context("spawn")) as pool,
          path.open("a",newline="") as f):
        writer = csv.DictWriter(f,pairs.FIELDS,lineterminator="\n")
        if not f.tell():
            writer.writeheader()
        for batch in plan[len(done)//(2*len(cpus)):]:
            results = []
            for i in range(2):
                jobs = [(cpu,t,ms[i],h,raw,pkgs[ms[i]]) for cpu,t,ms in batch]
                results.append(list(pool.map(job,jobs)))
            for pair in zip(*results,strict=True):
                writer.writerows(pair)
            f.flush()
            print(path.name,"batch",batch[0][1],flush=True)


def cohorts(cpus,load):
    # Both programs are fixed before any observations of the new profile.
    for name,group in (("slots",cpus),("loaded",load),("light",cpus[::2])):
        for label,h in (("hola",HOLA),("netbsd",NETBSD)):
            yield f"{label}-{name}.csv",h,group


def metadata(cpus,load):
    return dict(cpus=cpus,load=load,frozen=COMMIT,hola=HOLA,netbsd=NETBSD,slot_trials=TRIALS,
                focus_trials=pairs.TRIALS,extra_trials=pairs.EXTRA,runner=base.sha(Path(__file__)),
                pair_runner=base.sha(Path(pairs.__file__)),worker=base.sha(pairs.WORKER),
                prior=base.sha(prior.ARCHIVE/"comparison.csv"))


def config(pkgs,cpus,load):
    return dict(metadata(cpus,load),methods={
        m:pairs.chc_portfolio.settings(m,p,len(cpus)) for m,p in pkgs.items()})


def run(root,workers,pressure,resume):
    csv.field_size_limit(4<<20)
    previous,focus = history()
    dev = dict(chc26.load_dev())
    if dev.keys()!=previous.keys():
        raise ValueError("development set mismatch")
    cpus,load = (pairs.affinity(os.sched_getaffinity(0),n) for n in (workers,pressure))
    root.mkdir(parents=True,exist_ok=True)
    settings = root/"settings.json"
    with (pinned.package(commit=COMMIT,source_sha256=SOURCE) as control,
          pairs.bench.snapshot(E4) as current):
        pkgs = {E3:control,E4:current}
        cfg = config(pkgs,cpus,load)
        if settings.exists():
            if not resume or json.loads(settings.read_text())!=cfg:
                raise ValueError("identical snapshots and resources required to resume")
        elif any(root.iterdir()):
            raise ValueError("choose a fresh output directory")
        else:
            settings.write_text(json.dumps(cfg,indent=2)+"\n")
        ctx = get_context("spawn")
        queue = ctx.Queue()
        for cpu in cpus:
            queue.put(cpu)
        with ProcessPoolExecutor(workers,mp_context=ctx,initializer=pairs.pin,initargs=(queue,)) as pool:
            def batch(name,ids,trials):
                return pairs.batch(root/name,order(ids,trials),dev,pkgs,pool,resume)
            main = batch("runs.csv",dev,[0])
            more = changes(previous,focus,main)
            print("Repeating",len(focus),"focus and",len(more),"other changes",flush=True)
            batch("checks.csv",focus,range(1,pairs.TRIALS+1))
            batch("extra.csv",more,range(1,pairs.EXTRA+1))
        queue.close()
        for name,h,group in cohorts(cpus,load):
            slots(root/name,group,h,dev[h],pkgs,resume)


if __name__=="__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output",type=Path,default=OUT)
    parser.add_argument("--workers",type=int,default=8)
    parser.add_argument("--pressure",type=int,default=16)
    parser.add_argument("--resume",action="store_true")
    args = parser.parse_args()
    run(args.output,args.workers,args.pressure,args.resume)
