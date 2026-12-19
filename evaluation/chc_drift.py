"""Repeat shared losses versus the frozen development archive, without replacing main results."""
import argparse
from pathlib import Path

from .chc_deep_gap import DEEP,SOURCE,cohort,report
from .chc_deep_gap_report import write_csv
from .chc_evolve import run_batch


def shared_losses(archived,runs):
    present = set.intersection(*(set(r) for r in runs.values()))
    return sorted((present & report.solved(archived))-set.union(*(report.solved(r) for r in runs.values())))


def audit(folder,workers,run):
    info,old,_,_ = cohort()
    cfg,main = report.read(folder,info)
    if cfg["source"].get(DEEP)!=SOURCE or cfg["limit_ms"]!=10000 or len(main)!=2:
        raise ValueError("expected paired development run")
    keys = shared_losses(old[DEEP],main)
    if not keys:
        print("no shared losses")
        return
    data = [main]
    for i in (1,2):
        path = folder/f"drift{i}"
        methods = cfg["methods"][::-1] if i==1 else cfg["methods"]
        if run:
            run_batch(path,methods,keys,workers)
        meta,d = report.read(path,info)
        if (meta["ids"]!=keys or meta["methods"]!=methods or
                any(meta[k]!=cfg[k] for k in ("source","limit_ms","driver","python","z3"))):
            raise ValueError("different method, inputs or limits")
        if workers:
            report.replay(d,workers)
        data.append(d)
    rows = []
    for h in keys:
        for method in cfg["methods"]:
            before = old[DEEP][h]["status"]
            states = [obs[method][h]["status"] for obs in data]
            if set(states)-{before,"UNKNOWN","TIMEOUT"}:
                raise ValueError("conflicting observations")
            rows.append(dict(sha256=h,input=info[h]["input"],method=method,archived=before,
                             observed=" ".join(states),success=states.count(before),
                             wall_ms=" ".join(str(obs[method][h]["elapsed_ms"]) for obs in data)))
            print(Path(info[h]["input"]).name,method,states.count(before))
    write_csv(folder,"drift.csv",rows,run)


if __name__=="__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("folder",type=Path)
    p.add_argument("--run",action="store_true")
    p.add_argument("--workers",type=int,default=0)
    args = p.parse_args()
    if args.workers<0 or args.run and not args.workers:
        p.error("specify workers to collect fresh data")
    audit(args.folder,args.workers,args.run)
