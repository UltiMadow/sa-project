"""Audit eight-slot development runs. Preserve primary results and the old panel."""
import argparse
from pathlib import Path
from statistics import median

from . import context_view, mixed_budget
from .paced_trials import (baseline, previous, prior, rel, trials, report, stage, MAIN, NEW,
                            METHODS, SLOTS, previous_batch, selection)

CANDIDATE = "a17e078a8569092f529ed5b9e0082ad40abe99e2ae7c7f4cd3b72a2d9553c566"
SOURCES = dict(previous.SOURCES, **{NEW:CANDIDATE})
OLD = "context-steady-16"


def validate(cfg,keys,i):
    methods = METHODS[i:]+METHODS[:i]
    params = rel.protocol("repeat" if i else "dev", methods,keys)
    if (any(cfg[k]!=v for k,v in params.items()) or cfg["source"]!=SOURCES
            or cfg["driver"]!=stage.base.sha(Path(trials.__file__))
            or len(cfg["cpus"])!=SLOTS or len(set(cfg["cpus"]))!=SLOTS):
        raise ValueError("wrong methods, partition, solver, driver or execution slots")


def paired_cost(data,before,after):
    a,b = data[before],data[after]
    x,y = report.solved(a),report.solved(b)
    if a.keys()!=b.keys() or any(a[h]["status"]!=b[h]["status"] for h in x&y):
        raise ValueError("contradictory or unmatched decisions")
    rows = []
    for name,ids in (("proof",report.solved(a,report.P)&y),("error",report.solved(a,report.V)&y),
                     ("gain",y-x),("loss",x-y),("neither",set(a)-(x|y))):
        keys = sorted(ids)
        t,u = (sum(rs[h]["elapsed_ms"] for h in keys)/1000 for rs in (a,b))
        rows.append(dict(before=before,after=after,group=name,n=len(keys),
                         before_s=round(t,4),after_s=round(u,4),delta_s=round(u-t,4),
                         faster=sum(b[h]["elapsed_ms"]<a[h]["elapsed_ms"] for h in keys)))
    return rows


def historical_table(info,groups,rounds,old,ids):
    rows = []
    labels = {h:name for name,keys in groups.items() for h in keys}
    for h in ids:
        r = dict(sha256=h,input=info[h]["input"],history=labels.get(h,""),
                 steady16=old[MAIN][h]["status"])
        for m in METHODS:
            samples = [run[m][h] for run in rounds]
            outcomes = [s["status"] for s in samples]
            r.update({m:outcomes[0],m+"_hits":sum(s in (report.P,report.V) for s in outcomes),
                      m+"_primary_ms":samples[0]["elapsed_ms"],
                      m+"_median_ms":median(s["elapsed_ms"] for s in samples),
                      m+"_reason":samples[0].get("reason","")})
        rows.append(r)
    return rows


def stage_cost(data):
    a,b = data[MAIN],data[NEW]
    keys = report.solved(a)&report.solved(b)
    # Compare the same inputs in each row, keeping phase switches visible.
    switches = {}
    for h in sorted(keys):
        switches.setdefault((a[h]["phase"],b[h]["phase"]),[]).append(h)
    rows = []
    for (before,after),ids in sorted(switches.items()):
        row = dict(steady_phase=before,paced_phase=after,n=len(ids))
        for label,records in (("steady",a),("paced",b)):
            for key in ("elapsed_ms","import_ms","ice_ms","queries","rounds"):
                row[label+"_"+key] = round(sum(records[h][key] for h in ids),3)
        row["delta_s"] = round((row["paced_elapsed_ms"]-row["steady_elapsed_ms"])/1000,4)
        rows.append(row)
    return rows


def repeated_summary(rounds,panel,gains):
    rows = []
    for i,r in enumerate(rounds):
        for m in METHODS:
            solved = report.solved(r[m])
            rows.append(dict(round=i,method=m,n=len(panel),success=len(solved&panel),
                             historical_proofs=len(solved&gains),
                             median_ms=round(median(r[m][h]["elapsed_ms"] for h in panel),3),
                             wall_s=round(sum(r[m][h]["elapsed_ms"] for h in sorted(panel))/1000,4)))
    return rows


def compute(folder,workers,write):
    info,*_ = rel.cohort()
    if len(info)!=805:
        raise ValueError("expected the complete development split")
    groups,panel,old = previous_batch(info)
    cfg,data = report.read(folder,info)
    validate(cfg,sorted(info),0)
    ids = selection(panel,data,old)
    rounds = [data]
    for i in (1,2):
        path = folder/f"repeat{i}"
        args,run = report.read(path,info)
        validate(args,ids,i)
        if any(args[k]!=cfg[k] for k in ("cpus","z3","python")):
            raise ValueError("different repeat setup")
        rounds.append(run)
    retest,summary = prior.stability(info,rounds,ids,panel,METHODS)
    saved = historical_table(info,groups,rounds,old,ids)
    # Three independent within-batch comparisons, then two historical contrasts.
    combined = dict(data,**{OLD:old[MAIN]})
    pairs = [(m,NEW) for m in METHODS[:-1]]+[(OLD,MAIN),(OLD,NEW)]
    changes = [prior.delta(info,combined,a,b,set(info)) for a,b in pairs]
    parts = [row for a,b in pairs for row in paired_cost(combined,a,b)]
    stages = stage_cost(data)
    if workers:
        report.replay({(i,m):r for i,trial in enumerate(rounds) for m,r in trial.items()},workers)
    report.summarize(folder,write=write)
    misses,ext = mixed_budget.cohort()
    public = {h for h in misses if ext[h]}
    subsets = {"dev":set(info),"fixed":panel,**groups,"mixed-miss":set(misses),
               "external":public,"other-miss":set(misses)-public}
    for shape in sorted({r["shape"] for r in info.values()}):
        subsets[shape] = {h for h,r in info.items() if r["shape"]==shape}
    cost = []
    for group,keys in subsets.items():
        for m,records in combined.items():
            stats = report.stats({h:records[h] for h in sorted(keys)},info,cfg["limit_ms"])
            cost.append(dict(group=group,method=m,n=len(keys),
                             **{k:round(v,4) for k,v in stats.items()}))
    tables = {"paired":changes,"components":parts,"cost":cost,"phases":stages,
              "stability":summary,"retest":retest,"retention":saved,
              "rounds":repeated_summary(rounds,panel,groups["new-proof"])}
    for name,rows in tables.items():
        rel.write_csv(folder,name+".csv",rows,write)
    context_view.render(folder,write,METHODS,title="八槽开发集评测与预算调度",
                        labels=("M14.5","M14.4","长期对照","M14.6"))
    for name in ("repeat1","repeat2"):
        path = folder/name
        sums = "".join(f"{stage.base.sha(path/f)}  {f}\n" for f in report.RAW)
        if write:
            (path/"SHA256SUMS").write_text(sums)
        elif (path/"SHA256SUMS").read_text()!=sums:
            raise ValueError("changed repeat archive")
    for row in changes+summary:
        print(*row.values())


if __name__=="__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder",type=Path)
    parser.add_argument("--workers",type=int,choices=range(0,SLOTS+1),default=0)
    parser.add_argument("--write",action="store_true")
    args = parser.parse_args()
    compute(args.folder,args.workers,args.write)
