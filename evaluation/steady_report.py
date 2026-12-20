"""Audit the fixed historical panel separately from current paired differences."""
import argparse
from pathlib import Path
from statistics import median

from . import context_view
from .mixed_budget import cohort as misses
from .steady_trials import rel, prior, trials, stage, report, METHODS, MAIN, NEW, historical

CANDIDATE = "87a8705e91516bf9edda870262011f46625a06836848cb30366330ae26ca6f5e"
SOURCES = {MAIN:prior.CANDIDATE, rel.EARLY:rel.SOURCE_SHA, NEW:CANDIDATE}


def validate(config,keys,rotation):
    order = METHODS[rotation:]+METHODS[:rotation]
    params = rel.protocol("repeat" if rotation else "dev",order,keys)
    if (any(config[k]!=v for k,v in params.items()) or config["source"]!=SOURCES
            or config["driver"]!=stage.base.sha(Path(trials.__file__))):
        raise ValueError("unexpected snapshot, driver, method order or inputs")


def retention(info,groups,rounds):
    """Report the original verdict separately from all three repeat observations."""
    if len(rounds)!=3:
        raise ValueError("need three rounds")
    rows = []
    for group,ids in groups.items():
        expected = report.V if group=="lost-error" else report.P
        for h in sorted(ids):
            row = dict(history=group,sha256=h,input=info[h]["input"],expected=expected)
            for m in METHODS:
                obs = [run[m][h] for run in rounds]
                if any(r["status"] in (report.V,report.P) and r["status"]!=expected for r in obs):
                    raise ValueError("historical decision reversed")
                row.update({m:obs[0]["status"],m+"_hits":sum(r["status"]==expected for r in obs),
                            m+"_primary_ms":obs[0]["elapsed_ms"],
                            m+"_median_ms":median(r["elapsed_ms"] for r in obs),
                            m+"_reason":obs[0].get("reason","")})
            rows.append(row)
    return rows


def components(data,keys,baseline):
    """Additive decomposition. Unsuccessful observations keep their charged time."""
    a,b = data[baseline],data[NEW]
    x,y = report.solved(a),report.solved(b)
    result = []
    for label,subset in (("common",x&y),("gain",y-x),("loss",x-y),("neither",keys-(x|y))):
        t,u = (sum(r[h]["elapsed_ms"] for h in sorted(subset))/1000 for r in (a,b))
        result.append(dict(baseline=baseline,group=label,n=len(subset),
                           baseline_s=round(t,4),steady_s=round(u,4),delta_s=round(u-t,4)))
    return result


def historical_changes(info,data):
    """Context only. Never use a previous batch's timings in paired gains."""
    _,older = report.read(trials.ROOT/"context-trials",info)
    rows = []
    for m in (MAIN,rel.EARLY):
        for h in sorted(info):
            r,s = older[m][h],data[NEW][h]
            if r["status"]!=s["status"]:
                rows.append(dict(previous=m,sha256=h,input=info[h]["input"],
                                 old=r["status"],rerun=data[m][h]["status"],
                                 steady=s["status"],steady_reason=s["reason"]))
    return rows


def overhead(data):
    rows = []
    for method in (MAIN,rel.EARLY):
        a,b = data[method],data[NEW]
        common = report.solved(a)&report.solved(b)
        for decision in ("all",report.P,report.V):
            ids = sorted(h for h in common if decision=="all" or a[h]["status"]==decision)
            if not ids:
                continue
            def total(method,key):
                return round(sum(method[h][key] for h in ids)/1000,4)
            row = dict(baseline=method,status=decision,n=len(ids))
            for name,records in (("baseline",a),("steady",b)):
                for metric in ("elapsed_ms","cpu_ms","import_ms"):
                    row[name+"_"+metric[:-3]+"_s"] = total(records,metric)
                row[name+"_median_ms"] = median(records[h]["elapsed_ms"] for h in ids)
            row["steady_faster"] = sum(b[h]["elapsed_ms"]<a[h]["elapsed_ms"] for h in ids)
            rows.append(row)
    return rows


def compute(folder,workers,write):
    info,*_ = rel.cohort()
    if len(info)!=805:
        raise ValueError("wrong development cohort")
    groups,fixed = historical(info)
    cfg,data = report.read(folder,info)
    validate(cfg,sorted(info),0)
    ids = sorted(fixed | rel.changed(data))
    rounds = [data]
    for i in (1,2):
        path = folder/f"repeat{i}"
        args,results = report.read(path,info)
        validate(args,ids,i)
        if any(args[k]!=cfg[k] for k in ("cpus","z3","python")):
            raise ValueError("inconsistent trial setup")
        rounds.append(results)
    rows,totals = prior.stability(info,rounds,ids,fixed,METHODS)
    saved = retention(info,groups,rounds)
    if workers:
        report.replay({(i,m):r for i,batch in enumerate(rounds) for m,r in batch.items()},workers)
    report.summarize(folder,write=write)
    old,ext = misses()
    external = {h for h in old if ext[h]}
    paired = [prior.delta(info,data,a,b,set(info)) for a,b in
              ((MAIN,NEW),(rel.EARLY,NEW),(rel.EARLY,MAIN))]
    parts = [r for m in (MAIN,rel.EARLY) for r in components(data,set(info),m)]
    subsets = {"dev":set(info),"prior-miss":set(old),"external":external,
               "other-miss":set(old)-external,**groups}
    for shape in sorted({r["shape"] for r in info.values()}):
        subsets[shape] = {h for h,r in info.items() if r["shape"]==shape}
    cost = []
    for label,keys in subsets.items():
        for m in METHODS:
            stats = report.stats({h:data[m][h] for h in sorted(keys)},info,cfg["limit_ms"])
            cost.append(dict(group=label,method=m,n=len(keys),**{k:round(v,4) for k,v in stats.items()}))
    tables = {"historical":historical_changes(info,data),"overhead":overhead(data),
              "stability":totals,"retest":rows,"retention":saved,"paired":paired,"cost":cost,
              "components":parts,"changes":prior.cross(info,data,old,ext,rounds,ids,METHODS)}
    for name,records in tables.items():
        rel.write_csv(folder,name+".csv",records,write)
    context_view.render(folder,write,METHODS,title="稳定性与证明保留实验",
                        labels=("M14.4","对照","M14.5"))
    for name in ("repeat1","repeat2"):
        path = folder/name
        sums = "".join(f"{stage.base.sha(path/f)}  {f}\n" for f in report.RAW)
        if write:
            (path/"SHA256SUMS").write_text(sums)
        elif (path/"SHA256SUMS").read_text()!=sums:
            raise ValueError("changed repetition")
    for r in paired+totals:
        print(*r.values())


if __name__=="__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder",type=Path)
    parser.add_argument("--workers",type=int,default=0)
    parser.add_argument("--write",action="store_true")
    parser.add_argument("--directions",action="store_true",help="validate and weaken affine certificates on dev")
    args = parser.parse_args()
    compute(args.folder,args.workers,args.write)
    if args.directions:
        from . import context_evidence
        context_evidence.run(args.folder,args.write,profiles=(MAIN,NEW),validator=validate)
