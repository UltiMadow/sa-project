"""Audit time, precision and stability of the five context profiles on dev only."""
from collections import Counter
import csv
import argparse
from pathlib import Path
from statistics import median

from .context_trials import METHODS, focus
from . import context_trials as trials
from .chc_next import stage, report, ROOT
from .hull_release import cohort, EARLY, SOURCE_SHA, protocol, write_csv
from .mixed_budget import cohort as misses

CANDIDATE = "a0a9c5e9efa842b8919bc7296d99086015416fec7b2b2bac1ab780ba090d5948"


def validate(config, keys, rotation):
    order = METHODS[rotation:]+METHODS[:rotation]
    params = protocol("dev" if not rotation else "repeat", order, keys)
    if (any(config.get(k)!=v for k,v in params.items())
            or config["driver"]!=stage.base.sha(Path(trials.__file__))
            or config["source"]!={m:SOURCE_SHA if m==EARLY else CANDIDATE for m in METHODS}):
        raise ValueError("wrong baseline, candidate, rotation or cohort")


def delta(info, data, before, after, keys):
    a,b = data[before],data[after]
    row = dict(before=before,after=after,n=len(keys))
    for label,verdict in (("proof",report.P),("error",report.V)):
        left,right = (keys & report.solved(rs,verdict) for rs in (a,b))
        row.update({label+"_gain":len(right-left),label+"_loss":len(left-right)})
    common = keys & report.solved(a) & report.solved(b)
    if not common or any(a[h]["status"]!=b[h]["status"] for h in common):
        raise ValueError("no common or contradictory decisions")
    def cost(source, group, metric="elapsed_ms"):
        return sum(source[h][metric] for h in sorted(group))
    def percent(old,new):
        return round(100*(new/old-1),3) if old else None
    old,new = (cost(rows,keys) for rows in (a,b))
    old_common,new_common = (cost(rows,common) for rows in (a,b))
    row.update(wall_delta_s=round((new-old)/1000,3),wall_pct=percent(old,new),
               cpu_delta_s=round((cost(b,keys,"cpu_ms")-cost(a,keys,"cpu_ms"))/1000,3),
               common=len(common),common_delta_s=round((new_common-old_common)/1000,3),
               common_pct=percent(old_common,new_common),
               common_median_delta_ms=round(median(b[h]["elapsed_ms"]-a[h]["elapsed_ms"] for h in common),3))
    return row


def stability(info, rounds, ids, fixed, methods=METHODS):
    rows, totals = [], []
    if len(rounds)!=3 or not fixed<=set(ids):
        raise ValueError("unexpected repetitions")
    for h in ids:
        verdicts = set()
        for m in methods:
            observations = [run[m][h] for run in rounds]
            states = [r["status"] for r in observations]
            hits = [s for s in states if s in (report.P, report.V)]
            verdicts.update(hits)
            rows.append(dict(sha256=h,input=info[h]["input"],fixed=int(h in fixed),method=m,
                             hits=len(hits),sequence=" ".join(states),
                             times_ms=" ".join(str(r["elapsed_ms"]) for r in observations)))
        if len(verdicts)>1:
            raise ValueError("repeated decisions disagree")
    for name, keys in (("fixed",fixed),("all",set(ids))):
        for m in methods:
            subset = [r for r in rows if r["method"]==m and r["sha256"] in keys]
            counts = Counter(r["hits"] for r in subset)
            totals.append(dict(cohort=name,method=m,n=len(keys),trials=3*len(keys),
                               success=sum(r["hits"] for r in subset),always=counts[3],
                               sometimes=counts[1]+counts[2],never=counts[0],
                               total_s=round(sum(float(t) for r in subset for t in r["times_ms"].split())/1000,3)))
    return rows,totals


def cross(info,data,old,ext,rounds,ids,methods=METHODS):
    rows = []
    for h in sorted(set(old)|set(ids)):
        r = dict(sha256=h,input=info[h]["input"],group=info[h]["group"],shape=info[h]["shape"],
                 external=" ".join(ext.get(h,[])),prior_miss=int(h in old))
        for m in methods:
            result = data[m][h]
            r[m] = result["status"]
            r[m+"_reason"] = result.get("reason","")
            r[m+"_ms"] = result["elapsed_ms"]
            r[m+"_hits"] = sum(x[m][h]["status"] in (report.P,report.V) for x in rounds) if h in ids else ""
        rows.append(r)
    return rows


def compute(folder, workers, write):
    info,*_ = cohort()
    if len(info)!=805:
        raise ValueError("expected 805 development inputs")
    meta, data = report.read(folder,info)
    validate(meta,sorted(info),0)
    ids, fixed = focus(info,data)
    rounds = [data]
    for i in (1,2):
        sub = folder/f"repeat{i}"
        cfg,results = report.read(sub,info)
        validate(cfg,ids,i)
        if any(cfg[k]!=meta[k] for k in ("cpus","z3","python")):
            raise ValueError("different setup in repeats")
        rounds.append(results)
    # Each replay also checks consistency against the original rule/trace format.
    if workers:
        report.replay({(i,m):r for i,batch in enumerate(rounds) for m,r in batch.items()},workers)
    report.summarize(folder,write=write)
    old,ext = misses()
    focus_ids = {h for h in old if ext[h]}
    rows,totals = stability(info,rounds,ids,fixed)
    write_csv(folder,"stability.csv",totals,write)
    write_csv(folder,"retest.csv",rows,write)
    write_csv(folder,"changes.csv",cross(info,data,old,ext,rounds,ids),write)
    comparison = []
    for i,m in enumerate(METHODS[1:],1):
        for baseline in dict.fromkeys([EARLY,METHODS[i-1]]):
            comparison.append(delta(info,data,baseline,m,set(info)))
    write_csv(folder,"paired.csv",comparison,write)
    summaries = []
    for group,keys in (("dev", set(info)),("mixed", {h for h in info if info[h]["shape"]=="mixed"}),
                       ("prior-miss",set(old)),("external",focus_ids),("other-miss",set(old)-focus_ids)):
        for m in METHODS:
            subset = {h:data[m][h] for h in sorted(keys)}
            stats = report.stats(subset,info,meta["limit_ms"])
            summaries.append(dict(group=group,method=m,n=len(keys),
                                  **{k:round(v,4) for k,v in stats.items()}))
    write_csv(folder,"cost.csv",summaries,write)
    for t in totals:
        print(*t.values())
    for p in comparison:
        print(*p.values())
    for name in ("repeat1","repeat2"):
        root = folder/name
        checks = "".join(f"{stage.base.sha(root/f)}  {f}\n" for f in report.RAW)
        if write:
            (root/"SHA256SUMS").write_text(checks)
        elif (root/"SHA256SUMS").read_text()!=checks:
            raise ValueError("changed repetition")


if __name__=="__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder",type=Path)
    parser.add_argument("--workers",type=int,default=0)
    parser.add_argument("--write",action="store_true")
    args = parser.parse_args()
    compute(args.folder,args.workers,args.write)
