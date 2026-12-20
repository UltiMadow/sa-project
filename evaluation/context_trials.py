"""Paired early-hull development trials, including two rotated confirmation rounds."""
import argparse
import csv
import json
import os
from pathlib import Path
import platform

import z3

from . import hull_release as rel
from .chc_next import stage, ROOT, report, select

METHODS = [rel.EARLY, "context-flow", "context-split", "context-axis", "context-affine"]


def focus(info, data):
    with (ROOT/"mixed-profile/cases.csv").open() as f:
        direct = {r["sha256"] for r in csv.DictReader(f) if r["arm"]}
    extra = {h for h,r in info.items() if Path(r["input"]).name.removesuffix("_000.smt2")
             in ("nest-if6.c","NetBSD_g_Ctoc.c","bk-nat.c")}
    fixed = direct | set(select(info,"stress")) | extra
    if len(direct)!=11 or len(extra)!=3 or not fixed<=info.keys():
        raise ValueError("unexpected stability cohort")
    return sorted(fixed | rel.changed(data)), fixed


def measure(folder, keys, methods, dev, workers, packages):
    cpus = sorted(os.sched_getaffinity(0))[:min(workers,len(keys))]
    if workers<1 or not cpus or sorted(set(keys))!=keys or not set(keys)<=dev.keys():
        raise ValueError("invalid development batch")
    folder.mkdir(exist_ok=True,parents=True)
    proto = rel.protocol("dev" if len(keys)==805 else "repeat", methods, keys)
    cfg = dict(proto,cpus=cpus,driver=stage.base.sha(Path(__file__)),
               source={m:stage.pinned.fingerprint(packages[m]) for m in methods},
               z3=z3.get_version_string(),python=platform.python_version())
    meta, raw = folder/"config.json",folder/"runs.jsonl"
    if meta.exists():
        if json.loads(meta.read_text())!=cfg:
            raise ValueError("incompatible snapshot or host")
    elif raw.exists():
        raise ValueError("unidentified results")
    else:
        meta.write_text(json.dumps(cfg,indent=2)+"\n")
    done = {json.loads(line)[0]["sha256"] for line in raw.read_text().splitlines()} if raw.exists() else set()
    tasks = []
    for i,h in enumerate(keys):
        k = i%len(methods)
        if h not in done:
            tasks.append((h,dev[h],methods[k:]+methods[:k],10000))
    with raw.open("a") as out:
        batches = stage.run.blocks(tasks,[[c] for c in cpus],stage.job,packages)
        for i,batch in enumerate(batches,len(done)+1):
            out.write(json.dumps(batch,separators=(",",":"))+"\n")
            out.flush()
            if i%40==0 or i==len(keys):
                print(folder.name,i,len(keys),flush=True)


def run(folder, workers):
    info, *_ = rel.cohort()
    dev = dict(stage.chc26.load_dev())
    if set(dev)!=info.keys() or len(dev)!=805:
        raise ValueError("wrong development partition")
    with (stage.layers.snapshot("current") as new,
          stage.pinned.package(commit=rel.RELEASE,source_sha256=rel.SOURCE_SHA) as old):
        packages = {m:old if m==rel.EARLY else new for m in METHODS}
        measure(folder,sorted(info),METHODS,dev,workers,packages)
        cfg,data = report.read(folder,info)
        print(report.report(info,data,cfg["limit_ms"]),flush=True)
        ids, fixed = focus(info,data)
        for i in (1,2):
            measure(folder/f"repeat{i}",ids,METHODS[i:]+METHODS[:i],dev,workers,packages)


if __name__=="__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("folder",type=Path)
    p.add_argument("--workers",type=int,default=16)
    args = p.parse_args()
    run(args.folder,args.workers)
