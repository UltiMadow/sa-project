"""Four balanced, instrumented runs of each scheduler on eight prior dev cases."""
import argparse
from collections import Counter
import json
import os
from pathlib import Path
from statistics import median

from . import paced_probe
from .handoff_report import SOURCES, cohorts, validate
from .handoff_trials import (MAIN, METHODS, FACTORS, SLOTS, history, old, report, rel,
                             stage, snapshots)


def panel(info,archive,groups,elig):
    # All four old primary differences. Add two error regressions, an expensive
    # context repair and a slow prior ICE win on a wide input.
    chosen = groups["paced_gain"] | groups["paced_loss"]
    chosen |= {h for h,r in info.items() if Path(r["input"]).name.removesuffix("_000.smt2")
               in ("Gas","swimmingpool_9","nested9.c")}
    candidates = {h for h,r in archive[MAIN].items() if h not in chosen and elig[h]=="prefix"
                  and r["status"]==report.P and r.get("phase")=="ice"}
    # Use prior residual time as a proxy for prefix cost, not as its measurement.
    def residual(h):
        r = archive[MAIN][h]
        return (r["elapsed_ms"]-r["import_ms"]-r["ice_ms"],h)
    chosen.add(max(candidates,key=residual))
    if len(chosen)!=SLOTS:
        raise ValueError("unexpected diagnostic sample")
    return sorted(chosen)


def order(i):
    # Each arm occupies each ordinal position exactly once. Each ordered
    # pair occurs once as an adjacent pair within rounds.
    return [METHODS[(i+j)%4] for j in (0,1,3,2)]


def job(h,raw,offset,packages):
    rows = []
    for i in range(4):
        batch = paced_probe.job(h,raw,order(i+offset),packages)
        rows.extend(dict(r,trial=i) for r in batch)
    return rows


def summarize(rows,info,ids,cpus,data):
    records = []
    if len(rows)!=16*len(ids):
        raise ValueError("missing observations")
    for idx,h in enumerate(ids):
        block = rows[16*idx:16*(idx+1)]
        if len({r["cpu"] for r in block})!=1 or block[0]["cpu"] not in cpus:
            raise ValueError("unmatched execution slot")
        verdicts = {data[m][h]["status"] for m in METHODS}
        for i in range(4):
            for row,m in zip(block[4*i:4*i+4],order(idx+i),strict=True):
                if (row["sha256"]!=h or row["trial"]!=i or row["method"]!=m
                        or row["status"] not in (report.P,report.V,"UNKNOWN","TIMEOUT")
                        or not 0<row["elapsed_ms"]<=10000):
                    raise ValueError("invalid observation or order")
                verdicts.add(row["status"])
        if {report.P,report.V}<=verdicts:
            raise ValueError("contradiction in probe")
        for m in METHODS:
            rs = [r for r in block if r["method"]==m]
            events = [e for r in rs for e in r["events"]]
            prefix = sum(e.get("prefix_slice_ms") is not None for e in events if e["name"]=="bmc")
            handoff = sum(bool(e.get("handoff")) for e in events if e["name"]=="guard")
            if (prefix and not FACTORS[m][0]) or (handoff and not FACTORS[m][1]):
                raise ValueError("disabled scheduler activated")
            def med(name,key):
                observed = [e[key] for e in events if e["name"]==name and e.get(key) is not None]
                return round(median(observed),3) if observed else ""
            counts = Counter(r["status"] for r in rs)
            records.append(dict(sha256=h,input=info[h]["input"],method=m,cpu=block[0]["cpu"],
                                hits=counts[report.P]+counts[report.V],
                                statuses=" ".join(r["status"] for r in rs),
                                median_ms=round(median(r["elapsed_ms"] for r in rs),3),
                                prefix=prefix,handoff=handoff,bmc_ms=med("bmc","ms"),
                                guard_rounds=med("guard","rounds"),guard_ms=med("guard","ms"),
                                repair_left_ms=med("repair","left_ms"),repair_ms=med("repair","ms")))
    return records


def run(folder,measure):
    info,*_ = rel.cohort()
    groups,_,_,archive = history(info)
    keys = panel(info,archive,groups,cohorts(info))
    cfg,data = report.read(folder,info)
    validate(cfg,sorted(info),0)
    cpus = cfg["cpus"]
    destination = folder/"probe.jsonl"
    meta = dict(driver=stage.base.sha(Path(__file__)),worker=stage.base.sha(Path(paced_probe.__file__)),
                source=SOURCES,cpus=cpus,keys=keys,limit_ms=10000,limit_as=stage.base.LIMIT_AS)
    if measure:
        old.require_slots()
        dev = dict(stage.chc26.load_dev())
        if sorted(os.sched_getaffinity(0))[:SLOTS]!=cpus or set(dev)!=set(info):
            raise ValueError("unexpected host or cohort")
        tasks = [(h,dev[h],i) for i,h in enumerate(keys)]
        with snapshots() as packages:
            if any(stage.pinned.fingerprint(packages[m])!=SOURCES[m] for m in METHODS):
                raise ValueError("changed snapshots")
            batches = list(stage.run.blocks(tasks,[[cpu] for cpu in cpus],job,packages))
        rows = sorted((r for batch in batches for r in batch),key=lambda r:r["sha256"])
        destination.write_text("".join(json.dumps(x,separators=(",",":"))+"\n" for x in [meta,*rows]))
    header,*rows = map(json.loads,destination.read_text().splitlines())
    if header!=meta:
        raise ValueError("changed diagnostic protocol")
    result = summarize(rows,info,keys,cpus,data)
    rel.write_csv(folder,"probe.csv",result,measure)
    print("Verified",len(rows),"instrumented development observations on",len(keys),"inputs")


if __name__=="__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder",type=Path)
    parser.add_argument("--measure",action="store_true")
    args = parser.parse_args()
    run(args.folder,args.measure)
