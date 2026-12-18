"""Paired development measurements of per-search region atom reuse."""

import argparse
from concurrent.futures import ProcessPoolExecutor
import csv
import json
from multiprocessing import get_context
import os
from pathlib import Path

from . import chc_cached as prior
from .chc_cached import pairs, base, netbsd, pinned, chc26

E1 = prior.E
E2 = "cached-regions"
METHODS = E1,E2
COMMIT = "dcef9ff7738ea854602dc39bdaef4772ef057e76"
SOURCE = "e3acae05f7486431b9af0092044cd5352a96ae10901378791753eace17d5d0af"
HOLA = "0fa7380f6b910d3eef7865683335b6d9170e850e7979a4bd6d3a2697ea2250a9"
ARCHIVE = prior.ARCHIVE.parent/"regions"
OUT = prior.OUT.parent/"regions"


def history():
    with (prior.ARCHIVE/"comparison.csv").open() as f:
        rows = list(csv.DictReader(f))
    data = {r["sha256"]:r for r in rows}
    focus = {h for h,r in data.items() if r["focus"]=="1"}
    if (len(rows)!=805 or len(data)!=805 or len(focus)!=7 or not {HOLA,netbsd.TARGET}<=focus
            or data[HOLA]["input"]!="eldarica-misc/LIA/HOLA/31.c_000.smt2"
            or data[netbsd.TARGET]["input"]!=netbsd.NAME):
        raise ValueError("wrong development cohort")
    return data,focus


def changes(history,focus,main):
    return {r["sha256"] for r in main if r["status"]!=history[r["sha256"]][E1]}-focus


def order(ids,trials):
    for t in trials:
        for i,h in enumerate(sorted(ids)):
            yield h,t,METHODS[::-1] if (i+t)%2 else METHODS


def slot_order(cpus):
    for t in range(1,prior.SLOT_TRIALS+1):
        yield [(cpu,t,METHODS[::-1] if (i+t)%2 else METHODS) for i,cpu in enumerate(cpus)]


def netbsd_pairs(path,cpus,raw,pkgs,resume):
    """Reuse E1's uninstrumented worker with balanced waves at each load."""
    plan = list(slot_order(cpus))
    done = []
    if path.exists():
        if not resume:
            raise FileExistsError(path)
        expected = [(cpu,t,m) for batch in plan for cpu,t,ms in batch for m in ms]
        with path.open() as f:
            reader = csv.DictReader(f)
            if tuple(reader.fieldnames or ())!=pairs.FIELDS:
                raise ValueError("invalid columns")
            for v in reader:
                if v["sha256"]!=netbsd.TARGET:
                    raise ValueError("wrong slot input")
                done.append((int(v["cpu"]),int(v["trial"]),v["method"]))
        if len(done)%(2*len(cpus)) or done!=expected[:len(done)]:
            raise ValueError("incomplete or reordered NetBSD batch")
    with (ProcessPoolExecutor(len(cpus),mp_context=get_context("spawn")) as pool,
          path.open("a",newline="") as f):
        writer = csv.DictWriter(f,pairs.FIELDS,lineterminator="\n")
        if not f.tell():
            writer.writeheader()
        for batch in plan[len(done)//(2*len(cpus)):]:
            waves = []
            for i in range(2):
                jobs = [(cpu,ms[i],t,raw,pkgs[ms[i]]) for cpu,t,ms in batch]
                waves.append(list(pool.map(prior.slot_job,jobs)))
            for pair in zip(*waves,strict=True):
                writer.writerows(pair)
            f.flush()
            print(path.name,"batch",batch[0][1],flush=True)


def metadata(cpus,load):
    return dict(prior.metadata(cpus,load),frozen=COMMIT,hola=HOLA,
                prior=base.sha(prior.ARCHIVE/"comparison.csv"),
                slot_runner=base.sha(Path(prior.__file__)),runner=base.sha(Path(__file__)))


def run(root,workers,pressure,resume):
    csv.field_size_limit(4<<20)
    previous,focus = history()
    dev = dict(chc26.load_dev())
    if dev.keys()!=previous.keys():
        raise ValueError("wrong development set")
    allowed = os.sched_getaffinity(0)
    cpus,load = (pairs.affinity(allowed,n) for n in (workers,pressure))
    root.mkdir(parents=True,exist_ok=True)
    info = root/"settings.json"
    with (pinned.package(commit=COMMIT,source_sha256=SOURCE) as frozen,
          pairs.bench.snapshot(E2) as current):
        pkgs = {E1:frozen,E2:current}
        cfg = metadata(cpus,load)
        cfg["methods"] = {m:pairs.chc_portfolio.settings(m,p,len(cpus)) for m,p in pkgs.items()}
        if info.exists():
            if not resume or json.loads(info.read_text())!=cfg:
                raise ValueError("resume requires identical settings")
        elif any(root.iterdir()):
            raise ValueError("missing settings")
        else:
            info.write_text(json.dumps(cfg,indent=2)+"\n")
        ctx = get_context("spawn")
        queue = ctx.Queue()
        for cpu in cpus:
            queue.put(cpu)
        with ProcessPoolExecutor(workers,mp_context=ctx,initializer=pairs.pin,initargs=(queue,)) as pool:
            def batch(name,ids,trials):
                return pairs.batch(root/name,order(ids,trials),dev,pkgs,pool,resume)
            main = batch("runs.csv",dev,[0])
            other = changes(previous,focus,main)
            print("Rechecking",len(focus),"focus and",len(other),"changes",flush=True)
            batch("checks.csv",focus,range(1,pairs.TRIALS+1))
            batch("extra.csv",other,range(1,pairs.EXTRA+1))
        queue.close()
        for name,group in (("slots.csv",cpus),("loaded.csv",load)):
            netbsd_pairs(root/name,group,dev[netbsd.TARGET],pkgs,resume)


if __name__=="__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output",type=Path,default=OUT)
    parser.add_argument("--workers",type=int,default=8)
    parser.add_argument("--pressure",type=int,default=16)
    parser.add_argument("--resume",action="store_true")
    args = parser.parse_args()
    run(args.output,args.workers,args.pressure,args.resume)
