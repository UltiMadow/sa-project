"""Audit the 2 x 2 scheduling experiment and keep retests separate from scoring."""
import argparse
import csv
from pathlib import Path
from statistics import median

from . import context_report, context_view
from .handoff_trials import (
    BOTH, FACTORS, MAIN, METHODS, NEW, PROBE, ROOT, SLOTS,
    history, old, old_report, rel, report, selection, stage, trials,
)

SNAPSHOT = "fb818a84a115b01beeb955b5f853aabb415a75e3d8c9af57a91596d1d2cbc2bd"
SOURCES = {MAIN:old.previous.CANDIDATE, BOTH:old_report.CANDIDATE,
           PROBE:SNAPSHOT, NEW:SNAPSHOT}
PREVIOUS = "previous-steady"


def validate(cfg,keys,rotation):
    order = METHODS[rotation:]+METHODS[:rotation]
    params = rel.protocol("repeat" if rotation else "dev",order,keys)
    if (any(cfg[k]!=v for k,v in params.items()) or cfg["source"]!=SOURCES
            or cfg["driver"]!=stage.base.sha(Path(trials.__file__))
            or len(cfg["cpus"])!=SLOTS or len(set(cfg["cpus"]))!=SLOTS):
        raise ValueError("unexpected schedule, snapshot, input or CPU setup")


def eligibility(meta):
    """Necessary structural conditions only. A prior phase may already win."""
    bits = int(meta["bool_slots"])
    if int(meta["relations"])!=1 or int(meta["pc"]):
        return "neither"
    if bits>8 and bits+int(meta["int_slots"])>=32:
        return "prefix"
    if 2<=bits<=8:
        return "guard"
    return "neither"


def cohorts(info):
    with (ROOT/"frontend/multi-dev.csv").open() as f:
        meta = list(csv.DictReader(f))
    if (len(meta)!=805 or {r["sha256"] for r in meta}!=info.keys()
            or any(r["status"]!="IMPORTED" for r in meta)):
        raise ValueError("misaligned frontend data")
    return {r["sha256"]:eligibility(r) for r in meta}


def contrasts(data,keys,group):
    """Differences of cell totals. Positive time denotes additional cost."""
    totals = {}
    for m in METHODS:
        rs = data[m]
        totals[m] = dict(proved=len(report.solved(rs,report.P)&keys),
                         violated=len(report.solved(rs,report.V)&keys),
                         wall_s=sum(rs[h]["elapsed_ms"] for h in sorted(keys))/1000,
                         cpu_s=sum(rs[h]["cpu_ms"] for h in sorted(keys))/1000)
    rows = []
    for name,on,off in (("prefix-alone",PROBE,MAIN),("prefix-with-guard",BOTH,NEW),
                        ("guard-alone",NEW,MAIN),("guard-with-prefix",BOTH,PROBE)):
        rows.append(dict(group=group,n=len(keys),effect=name,
                         **{k:round(totals[on][k]-v,4) for k,v in totals[off].items()}))
    return rows


def trace(info,rounds,ids,groups,old_data,elig):
    if len(rounds)!=3:
        raise ValueError("expected a primary result and two independent repeats")
    rows = []
    for h in ids:
        item = dict(sha256=h,input=info[h]["input"],eligible=elig[h],
                    history=" ".join(k for k,v in groups.items() if h in v),
                    previous_steady=old_data[MAIN][h]["status"],previous_paced=old_data[BOTH][h]["status"])
        verdicts = {item["previous_steady"],item["previous_paced"]} & {report.P,report.V}
        for m in METHODS:
            sample = [trial[m][h] for trial in rounds]
            hits = [r["status"] for r in sample if r["status"] in (report.P,report.V)]
            verdicts.update(hits)
            item.update({m:sample[0]["status"],m+"_hits":len(hits),
                         m+"_ms":sample[0]["elapsed_ms"],
                         m+"_median_ms":median(r["elapsed_ms"] for r in sample),
                         m+"_reason":sample[0].get("reason","")})
        if len(verdicts)>1:
            raise ValueError("contradictory verdicts across snapshots or repetitions")
        rows.append(item)
    return rows


def repetitions(rounds,fixed,previous,ids,groups):
    rows = []
    panels = {"fixed":fixed,"previous":previous,"all":set(ids),**groups}
    for name,keys in panels.items():
        for m in METHODS:
            solved = [report.solved(run[m])&keys for run in rounds]
            always = set.intersection(*solved)
            ever = set.union(*solved)
            rows.append(dict(panel=name,method=m,n=len(keys),primary=len(solved[0]),
                             repeat1=len(solved[1]),repeat2=len(solved[2]),
                             successes=sum(map(len,solved)),always=len(always),
                             sometimes=len(ever-always),never=len(keys-ever)))
    return rows


def compute(folder,workers,write):
    info,*_ = rel.cohort()
    groups,fixed,previous,archive = history(info)
    eligible = cohorts(info)
    cfg,data = report.read(folder,info)
    validate(cfg,sorted(info),0)
    ids = selection(previous,data,archive)
    rounds = [data]
    for i in (1,2):
        path = folder/f"repeat{i}"
        args,records = report.read(path,info)
        validate(args,ids,i)
        if any(args[k]!=cfg[k] for k in ("cpus","z3","python")):
            raise ValueError("different repeat environment")
        rounds.append(records)
    details = trace(info,rounds,ids,groups,archive,eligible)
    retest,summary = context_report.stability(info,rounds,ids,fixed,METHODS)
    stats = repetitions(rounds,fixed,previous,ids,groups)
    combined = dict(data,**{PREVIOUS:archive[MAIN]})
    pairs = [(MAIN,NEW),(MAIN,PROBE),(MAIN,BOTH),(PROBE,BOTH),(NEW,BOTH),
             (BOTH,NEW),(PREVIOUS,MAIN),(PREVIOUS,NEW)]
    changes = [context_report.delta(info,combined,a,b,set(info)) for a,b in pairs]
    pieces = [r for a,b in pairs for r in old_report.paired_cost(combined,a,b)]
    effects,cost = [],[]
    panels = {"dev":set(info)}
    for label in ("guard","prefix","neither"):
        panels[label] = {h for h,v in eligible.items() if v==label}
    for name,keys in panels.items():
        effects.extend(contrasts(data,keys,name))
    for shape in sorted({r["shape"] for r in info.values()}):
        panels[shape] = {h for h,r in info.items() if r["shape"]==shape}
    panels["validated"] = {h for h in info if info[h]["label"]=="sat_validated"}
    for name,keys in panels.items():
        for m in METHODS:
            result = report.stats({h:data[m][h] for h in sorted(keys)},info,cfg["limit_ms"])
            cost.append(dict(group=name,method=m,n=len(keys),prefix=FACTORS[m][0],guard=FACTORS[m][1],
                             **{k:round(v,4) for k,v in result.items()}))
    if workers:
        report.replay({(i,m):r for i,chunk in enumerate(rounds) for m,r in chunk.items()},workers)
    report.summarize(folder,write=write)
    tables = {"effects":effects,"cost":cost,"paired":changes,"components":pieces,
              "retention":details,"stability":summary,"retest":retest,"rounds":stats}
    for name,rows in tables.items():
        rel.write_csv(folder,name+".csv",rows,write)
    context_view.render(folder,write,METHODS,title="BMC 与守卫调度消融",
                        labels=("M14.5","仅 BMC","M14.6","M14.7"))
    for name in ("repeat1","repeat2"):
        path = folder/name
        sums = "".join(f"{stage.base.sha(path/f)}  {f}\n" for f in report.RAW)
        if write:
            (path/"SHA256SUMS").write_text(sums)
        elif (path/"SHA256SUMS").read_text()!=sums:
            raise ValueError("changed retest records")
    for row in changes+summary:
        print(*row.values())


if __name__=="__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder",type=Path)
    parser.add_argument("--workers",type=int,choices=(0,SLOTS),default=0)
    parser.add_argument("--write",action="store_true")
    args = parser.parse_args()
    compute(args.folder,args.workers,args.write)
