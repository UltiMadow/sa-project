"""Pair a new candidate against pinned M11.5 on the development partition only."""
import argparse
import csv
import io
import json
import os
from pathlib import Path
import platform

from . import chc_stage as stage, chc_stage_report as report
from .chc_deep_gap import ROOT,cohort
from .chc_phase_cost import compare

BASE = "quadratic-chc"
COMMIT = "5c61373a7b561cabd4fac4b7bbd9ffd9bbddedd5"
SOURCE = "ac79ed814ee796a531677c6d5a10e870bfa74af4db53cda3fc947ec6a7932103"
GROUPS = ("filters","stress","multi","dev","mixed","misses")
STRESS = ("31.c","34.c","21.c","03.c","NetBSD_loop_int.c","MESI_i3_e1_447_e1_1292",
          "nest-len.c","Gas","cd","pldi08.c","rsolv","break_safe.c-1")


def select(info,group):
    if group not in GROUPS:
        raise ValueError(group)
    if group in ("stress","filters"):
        names = STRESS if group=="stress" else STRESS[4:10]
        selected = {h for h,r in info.items() if Path(r["input"]).name.removesuffix("_000.smt2") in names
                    and (not Path(r["input"]).name[:2].isdigit() or "HOLA/" in r["input"])}
        if len(selected)!=len(names):
            raise ValueError("unexpected stress programs")
        if group=="filters":
            with (ROOT/"deep-gap/misses.csv").open() as f:
                conflicts = {r["sha256"] for r in csv.DictReader(f) if r["ctx"]=="unsafe abstraction"}
            if len(conflicts)!=47 or not conflicts<=info.keys() or conflicts&selected:
                raise ValueError("unexpected historical conflicts")
            selected.update(conflicts)
        return sorted(selected)
    if group=="misses":
        with (ROOT/"quadratic/changes.csv").open() as f:
            return sorted(r["sha256"] for r in csv.DictReader(f) if r["residual"]=="1")
    return sorted(h for h,r in info.items() if group=="dev" or r["shape"]==group)


def run_batch(folder,methods,keys,workers):
    import z3
    inputs = dict(stage.chc26.load_dev())
    if not set(keys)<=inputs.keys() or sorted(set(keys))!=keys or not keys:
        raise ValueError("invalid development IDs")
    cpus = sorted(os.sched_getaffinity(0))[:min(len(keys),workers)]
    if not cpus:
        raise ValueError("missing cores")
    folder.mkdir(parents=True,exist_ok=True)
    with stage.layers.snapshot("current") as pkg, stage.pinned.package(commit=COMMIT,source_sha256=SOURCE) as pinned:
        packages = {m:pinned if m==BASE else pkg for m in methods}
        sha = stage.base.sha
        cfg = dict(methods=methods,source={m:stage.pinned.fingerprint(v) for m,v in packages.items()},
                   runner=sha(Path(stage.__file__)),driver=sha(Path(__file__)),
                   worker=sha(Path(stage.layers.__file__)),timer=sha(Path(stage.run.__file__)),
                   dev=stage.chc26.PARTITIONS["dev"],cpus=cpus,limit_ms=10000,
                   limit_as=stage.base.LIMIT_AS,z3=z3.get_version_string(),
                   python=platform.python_version(),ids="dev" if len(keys)==805 else keys)
        raw,meta = folder/"runs.jsonl",folder/"config.json"
        if meta.exists():
            if cfg!=json.loads(meta.read_text()):
                raise ValueError("incompatible configuration")
        elif raw.exists():
            raise ValueError("unidentified data")
        else:
            meta.write_text(json.dumps(cfg,indent=2)+"\n")
        done = {json.loads(line)[0]["sha256"] for line in raw.read_text().splitlines()} if raw.exists() else set()
        tasks = [(h,inputs[h],methods[::-1] if i%2 else methods,10000)
                 for i,h in enumerate(keys) if h not in done]
        with raw.open("a") as f:
            for i,batch in enumerate(stage.run.blocks(tasks,[[c] for c in cpus],stage.job,packages),1+len(done)):
                f.write(json.dumps(batch,separators=(",",":"))+"\n")
                f.flush()
                if i%50==0 or i==len(keys):
                    print(folder.name,i,len(keys),flush=True)


def evaluate(folder,method,group,workers,repeat,run):
    info,_,_,_ = cohort()
    keys = select(info,group)
    if not set(keys)<=info.keys():
        raise ValueError("outside development set")
    methods = [BASE,method]
    if run:
        run_batch(folder,methods,keys,workers)
    cfg,data = report.read(folder,info)
    if (sorted(data[BASE])!=keys or cfg["methods"]!=methods or cfg["limit_ms"]!=10000
            or cfg["source"][BASE]!=SOURCE or cfg["driver"]!=stage.base.sha(Path(__file__))):
        raise ValueError("wrong baseline or cohort")
    report.summarize(folder,write=run,workers=workers)
    compare(folder,write=run)
    arch,old = report.read(ROOT/"quadratic",info)
    if arch["source"][BASE]!=SOURCE:
        raise ValueError("wrong baseline archive")
    focus = [h for h in keys if group=="stress" or len({old[BASE][h]["status"],
              data[BASE][h]["status"],data[method][h]["status"]})>1]
    all_runs = [data]
    if not focus or not repeat:
        return
    for i in range(1,repeat+1):
        out = folder/("repeat"+str(i))
        order = methods[::-1] if i%2 else methods
        if run:
            run_batch(out,order,focus,workers)
        meta,d = report.read(out,info)
        if (meta["ids"]!=focus or meta["methods"]!=order or
                any(meta[k]!=cfg[k] for k in ("source","limit_ms","driver","python","z3"))):
            raise ValueError("invalid repeat")
        if workers:
            report.replay(d,workers)
        all_runs.append(d)
    f = io.StringIO()
    w = csv.writer(f,lineterminator="\n")
    w.writerow(["sha256","input","method","success","observations","wall_ms"])
    for h in focus:
        solved = set()
        for m in methods:
            obs = [d[m][h] for d in all_runs]
            states = [o["status"] for o in obs]
            hits = [s for s in states if s in ("PROVED","VIOLATED")]
            solved.update(hits)
            w.writerow([h,info[h]["input"],m,len(hits)," ".join(states),
                        " ".join(str(o["elapsed_ms"]) for o in obs)])
        if len(solved)>1:
            raise ValueError("conflicting observations")
    path = folder/"retest.csv"
    if run:
        path.write_text(f.getvalue())
    elif path.read_text()!=f.getvalue():
        raise ValueError("changed retest")
    print("checked",len(keys),"pairs and",repeat,"retests of",len(focus),"inputs")


if __name__=="__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("folder",type=Path)
    p.add_argument("method")
    p.add_argument("group",choices=GROUPS)
    p.add_argument("--workers",type=int,default=0)
    p.add_argument("--repeat",type=int,default=2)
    p.add_argument("--run",action="store_true")
    a = p.parse_args()
    if a.repeat<0 or a.method==BASE or a.workers<0 or a.run and not a.workers:
        p.error("expected distinct methods, workers and nonnegative repeats")
    evaluate(a.folder,a.method,a.group,a.workers,a.repeat,a.run)
