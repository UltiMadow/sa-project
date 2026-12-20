"""Factorial scheduling ablation on the locked 805-case development partition."""
import argparse
from contextlib import contextmanager
from pathlib import Path

from . import paced_report as old_report, paced_trials as old
from .paced_trials import MAIN, SLOTS, ROOT, stage, trials, rel, report

RELEASE = "dbda5006392047cb5448fd248c4fd83f60004ce1"
PROBE, BOTH, NEW = "context-probe", old.NEW, "context-handoff"
# (paced prefix, early guard handoff). The last method is the candidate.
FACTORS = {MAIN:(0,0), PROBE:(1,0), BOTH:(1,1), NEW:(0,1)}
METHODS = list(FACTORS)


def history(info):
    groups,fixed,older = old.previous_batch(info)
    meta,rows = report.read(ROOT/"paced-context",info)
    old_report.validate(meta,sorted(info),0)
    previous = set(old.selection(fixed,rows,older))
    gains = report.solved(rows[BOTH],report.P)-report.solved(rows[MAIN],report.P)
    losses = report.solved(rows[MAIN],report.P)-report.solved(rows[BOTH],report.P)
    if (len(previous),len(gains),len(losses))!=(43,1,3):
        raise ValueError("unexpected historical scheduling comparison")
    groups.update(paced_gain=gains,paced_loss=losses)
    return groups,fixed,previous,rows


def selection(previous,data,archived):
    # Include even unanimous changes relative to the last main release.
    return sorted(previous | rel.changed({**data,"archived":archived[MAIN]}))


@contextmanager
def snapshots():
    with (stage.layers.snapshot("current") as toggles,
          stage.pinned.package(commit=old.RELEASE,source_sha256=old.previous.CANDIDATE) as main,
          stage.pinned.package(commit=RELEASE,source_sha256=old_report.CANDIDATE) as both):
        yield {MAIN:main, PROBE:toggles, BOTH:both, NEW:toggles}


def run(folder):
    old.require_slots()
    info,*_ = rel.cohort()
    dev = dict(stage.chc26.load_dev())
    if len(dev)!=805 or set(dev)!=info.keys():
        raise ValueError("wrong development partition")
    _,_,previous,archive = history(info)
    with snapshots() as packages:
        trials.measure(folder,sorted(info),METHODS,dev,SLOTS,packages)
        cfg,data = report.read(folder,info)
        print(report.report(info,data,cfg["limit_ms"]),flush=True)
        keys = selection(previous,data,archive)
        for i in (1,2):
            order = METHODS[i:]+METHODS[:i]
            trials.measure(folder/f"repeat{i}",keys,order,dev,SLOTS,packages)


if __name__=="__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder",type=Path)
    run(parser.parse_args().folder)
