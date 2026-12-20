"""Four frozen packages. Only the CHC-COMP development partition, eight slots."""
import argparse
from contextlib import contextmanager
import os
from pathlib import Path

from . import steady_report as previous, steady_trials as baseline
from .steady_trials import stage, trials, rel, prior, report, ROOT

SLOTS = 8
RELEASE = "a3b65f176905661d0b7afd9f1a46827dd77e4e1c"
MAIN, NEW = baseline.NEW, "context-paced"
METHODS = [MAIN, baseline.MAIN, rel.EARLY, NEW]


def previous_batch(info):
    groups,fixed = baseline.historical(info)
    cfg,rows = report.read(ROOT/"steady-context",info)
    previous.validate(cfg,sorted(info),0)
    panel = fixed | rel.changed(rows)
    if len(panel)!=40 or len(cfg["cpus"])!=16:
        raise ValueError("wrong historical panel")
    return groups,panel,rows


def require_slots():
    if len(os.sched_getaffinity(0)) < SLOTS:
        raise ValueError("eight logical CPUs required")


@contextmanager
def snapshots():
    with (stage.layers.snapshot("current") as new,
          stage.pinned.package(commit=RELEASE,source_sha256=previous.CANDIDATE) as main,
          stage.pinned.package(commit=baseline.RELEASE,source_sha256=prior.CANDIDATE) as affine,
          stage.pinned.package(commit=rel.RELEASE,source_sha256=rel.SOURCE_SHA) as early):
        yield {MAIN:main,baseline.MAIN:affine,rel.EARLY:early,NEW:new}


def selection(panel,data,old):
    # Every new difference, even losses shared by all four current versions.
    cross = rel.changed({MAIN:old[MAIN],NEW:data[MAIN],"candidate":data[NEW]})
    return sorted(panel | rel.changed(data) | cross)


def run(folder):
    require_slots()
    info,*_ = rel.cohort()
    dev = dict(stage.chc26.load_dev())
    if len(dev)!=805 or set(dev)!=info.keys():
        raise ValueError("wrong development partition")
    _,panel,old = previous_batch(info)
    with snapshots() as packages:
        trials.measure(folder,sorted(info),METHODS,dev,SLOTS,packages)
        cfg,data = report.read(folder,info)
        print(report.report(info,data,cfg["limit_ms"]),flush=True)
        keys = selection(panel,data,old)
        for i in (1,2):
            order = METHODS[i:]+METHODS[:i]
            trials.measure(folder/f"repeat{i}",keys,order,dev,SLOTS,packages)


if __name__=="__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder",type=Path)
    run(parser.parse_args().folder)
