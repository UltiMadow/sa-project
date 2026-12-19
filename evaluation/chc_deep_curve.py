"""Independent paired resource curves on the two historical dev misses."""
import argparse
from concurrent.futures import ProcessPoolExecutor
import csv
import io
import json
from multiprocessing import get_context
import os
from pathlib import Path

from . import chc_stage as stage, chc_stage_report as report

METHODS = [stage.E5,"deep-chc"]
SECONDS = (10,30,60,120)


def pair(folder,seconds,ids,cpus):
    os.sched_setaffinity(0,cpus)
    stage.evaluate(folder/str(seconds),METHODS,len(cpus),ids=ids,limit=seconds*1000,resume=True)


def checks(folder,run=False,workers=0):
    info,_,errors = report.cohort()
    if len(errors)!=2:
        raise ValueError("expected the two frozen dev errors")
    cfg = json.loads((folder/"config.json").read_text())
    if cfg["methods"]!=METHODS or cfg["ids"]!="dev":
        raise ValueError("expected full paired run")
    root = folder/"curve"
    if run:
        cpus = sorted(os.sched_getaffinity(0))
        if len(cpus)<8:
            raise ValueError("eight CPUs required for four concurrent pairs of inputs")
        with ProcessPoolExecutor(4,mp_context=get_context("spawn")) as pool:
            jobs = [pool.submit(pair,root,t,sorted(errors),cpus[2*i:2*i+2])
                    for i,t in enumerate(SECONDS)]
            for job in jobs:
                job.result()

    f = io.StringIO()
    w = csv.writer(f,lineterminator="\n")
    w.writerow(["sha256","input","limit_s","method","status","elapsed_ms","peak_kib","phase","depth"])
    evidence = {}
    for t in SECONDS:
        meta,data = report.read(root/str(t),info)
        if (meta["ids"]!=sorted(errors) or meta["limit_ms"]!=1000*t
                or any(meta[k]!=cfg[k] for k in ("methods","source","python","z3"))):
            raise ValueError("wrong budget, inputs or solver")
        for h in sorted(errors):
            for m in METHODS:
                row = data[m][h]
                depth = json.loads(row["certificate"])["depth"] if row["status"]==report.V else ""
                w.writerow([h,info[h]["input"],t,m,row["status"],row["elapsed_ms"],
                            row["peak_kib"],row.get("phase",""),depth])
            if data[METHODS[0]][h]["cpu"]!=data[METHODS[1]][h]["cpu"]:
                raise ValueError("unpaired CPUs")
        for m,r in data.items():
            evidence[t,m] = r
    if workers:
        report.replay(evidence,workers)
    path = folder/"curve.csv"
    if run:
        path.write_text(f.getvalue())
    elif f.getvalue()!=path.read_text():
        raise ValueError("resource curve changed")
    print(f.getvalue())


if __name__=="__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("folder",type=Path)
    p.add_argument("--run",action="store_true")
    p.add_argument("--workers",type=int,default=0)
    args = p.parse_args()
    checks(args.folder,args.run,args.workers)
