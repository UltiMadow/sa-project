"""Three pinned solver snapshots, 805 development inputs and rotated repeats."""
import argparse
from pathlib import Path

from . import context_report as prior, context_trials as trials, hull_release as rel
from .chc_next import stage, ROOT, report

MAIN, NEW = "context-affine", "context-steady"
METHODS = [MAIN, rel.EARLY, NEW]
RELEASE = "bc88bc03854303a244bb2060b955d25b44a42528"


def historical(info):
    """Select the old gains/losses and repeat panel before the new race."""
    folder = ROOT/"context-trials"
    cfg, data = report.read(folder,info)
    prior.validate(cfg,sorted(info),0)
    panel,_ = trials.focus(info,data)
    a,b = data[rel.EARLY],data[MAIN]
    groups = {
        "new-proof":report.solved(b,report.P)-report.solved(a,report.P),
        "lost-proof":report.solved(a,report.P)-report.solved(b,report.P),
        "lost-error":report.solved(a,report.V)-report.solved(b,report.V),
    }
    if (list(map(len,groups.values()))!=[11,3,1] or len(panel)!=36
            or not set.union(*groups.values())<=set(panel)):
        raise ValueError("unexpected historical cohorts")
    return groups, set(panel)


def run(folder,workers):
    info,*_ = rel.cohort()
    dev = dict(stage.chc26.load_dev())
    if len(dev)!=805 or set(dev)!=info.keys():
        raise ValueError("wrong development partition")
    _,fixed = historical(info)
    with (stage.layers.snapshot("current") as new,
          stage.pinned.package(commit=RELEASE,source_sha256=prior.CANDIDATE) as main,
          stage.pinned.package(commit=rel.RELEASE,source_sha256=rel.SOURCE_SHA) as early):
        packages = {MAIN:main,rel.EARLY:early,NEW:new}
        trials.measure(folder,sorted(info),METHODS,dev,workers,packages)
        cfg,data = report.read(folder,info)
        print(report.report(info,data,cfg["limit_ms"]),flush=True)
        ids = sorted(fixed | rel.changed(data))
        for i in (1,2):
            order = METHODS[i:]+METHODS[:i]
            trials.measure(folder/f"repeat{i}",ids,order,dev,workers,packages)


if __name__=="__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder",type=Path)
    parser.add_argument("--workers",type=int,default=16)
    args = parser.parse_args()
    run(args.folder,args.workers)
