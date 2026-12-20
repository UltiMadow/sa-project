"""Secondary sensitivity check. Never pool these results with the 805-case run."""
import argparse
from pathlib import Path
from statistics import median

from . import steady_report as audit
from .steady_trials import MAIN, NEW, METHODS, RELEASE, historical, trials, prior, rel, stage, report

EXTRA = {"Gas","bound.c","gulwani_cegar2.c","loop_unswitching_merged_safe.c-1","up5.c"}


def panel(info):
    groups,_ = historical(info)
    extra = {h for h,r in info.items() if Path(r["input"]).name.removesuffix("_000.smt2") in EXTRA}
    ids = sorted(set.union(extra,*groups.values()))
    if len(ids)!=20:
        raise ValueError("unexpected diagnostic panel")
    return ids,groups


def run(folder):
    info,*_ = rel.cohort()
    keys,_ = panel(info)
    dev = dict(stage.chc26.load_dev())
    if len(dev)!=805 or set(dev)!=info.keys():
        raise ValueError("wrong development partition")
    with (stage.layers.snapshot("current") as new,
          stage.pinned.package(commit=RELEASE,source_sha256=prior.CANDIDATE) as main,
          stage.pinned.package(commit=rel.RELEASE,source_sha256=rel.SOURCE_SHA) as early):
        packages = {MAIN:main,rel.EARLY:early,NEW:new}
        if stage.pinned.fingerprint(new)!=audit.CANDIDATE:
            raise ValueError("candidate changed")
        for i in range(3):
            order = METHODS[i:]+METHODS[:i]
            trials.measure(folder/f"load{i}",keys,order,dev,8,packages)


def timing(rows):
    return dict(solved=sum(r["status"] in (report.P,report.V) for r in rows),
                import_median_ms=round(median(r["import_ms"] for r in rows),3),
                cpu_share=round(sum(r["cpu_ms"] for r in rows)/sum(r["elapsed_ms"] for r in rows),4),
                wall_s=round(sum(r["elapsed_ms"] for r in rows)/1000,3))


def compute(folder,workers,write):
    info,*_ = rel.cohort()
    keys,groups = panel(info)
    cfg,data = report.read(folder,info)
    audit.validate(cfg,sorted(info),0)
    focus = historical(info)[1] | rel.changed(data)
    control = [data]
    for i in (1,2):
        args,batch = report.read(folder/f"repeat{i}",info)
        audit.validate(args,sorted(focus),i)
        control.append(batch)
    runs = []
    for i in range(3):
        path = folder/f"load{i}"
        params,batch = report.read(path,info)
        order = METHODS[i:]+METHODS[:i]
        expected = rel.protocol("repeat",order,keys)
        if (any(params[k]!=v for k,v in expected.items()) or params["cpus"]!=cfg["cpus"][:8]
                or len(params["cpus"])!=8 or any(params[k]!=cfg[k] for k in ("python","z3","source","driver"))):
            raise ValueError("different trial setup")
        runs.append(batch)
        sums = "".join(f"{stage.base.sha(path/f)}  {f}\n" for f in report.RAW)
        if write:
            (path/"SHA256SUMS").write_text(sums)
        elif (path/"SHA256SUMS").read_text()!=sums:
            raise ValueError("changed load trial")
    if workers:
        report.replay({(i,m):r for i,batch in enumerate(runs) for m,r in batch.items()},workers)
    matched = sorted(set(keys)&focus)
    rows = []
    for name,seq,ids in (("primary-panel",control,sorted(focus)),("primary-matched",control,matched),
                         ("secondary-matched",runs,matched),("secondary",runs,keys)):
        for i,batch in enumerate(seq):
            for m in METHODS:
                sample = [batch[m][h] for h in ids]
                hits = report.solved(batch[m])
                rows.append(dict(panel=name,trial=i,method=m,n=len(ids),
                                 new_proofs=len(groups["new-proof"]&hits),**timing(sample)))
    rel.write_csv(folder,"load.csv",rows,write)
    details,summary = prior.stability(info,runs,keys,set(matched),METHODS)
    rel.write_csv(folder,"load_retest.csv",details,write)
    rel.write_csv(folder,"load_stability.csv",summary,write)
    for row in summary:
        print(*row.values())


if __name__=="__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder",type=Path)
    parser.add_argument("--workers",type=int,default=0)
    parser.add_argument("--measure",action="store_true")
    parser.add_argument("--write",action="store_true")
    args = parser.parse_args()
    if args.measure:
        run(args.folder)
    compute(args.folder,args.workers,args.write)
