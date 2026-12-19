"""Count eligible dev inputs, independently of whether an earlier phase solves them."""
import argparse
from concurrent.futures import ProcessPoolExecutor
import csv
import io
import json
from multiprocessing import get_context
from pathlib import Path

from . import chc_stage_report as report
from .chc_deep_curve import METHODS


def inspect(item):
    from loopinv.chc import parse_chc
    from loopinv.deep_probe import plans
    h,raw = item
    return h,list(plans(parse_chc(raw.decode()).loop,None))


def table(folder,workers,write):
    run = report.run
    info,_,errors = report.cohort()
    cfg,data = report.read(folder,info)
    if cfg["ids"]!="dev" or cfg["methods"]!=METHODS:
        raise ValueError("need the full dev comparison")
    with ProcessPoolExecutor(workers,mp_context=get_context("spawn")) as pool:
        choices = dict(pool.map(inspect,run.chc26.load_dev(),chunksize=4))
    if choices.keys()!=info.keys():
        raise ValueError("incomplete eligibility count")
    f = io.StringIO()
    w = csv.writer(f,lineterminator="\n")
    w.writerow(["sha256","input","plans","historical_error","E5","candidate","phase","verified_depth"])
    for h in sorted(info):
        base,new = (data[m][h] for m in METHODS)
        if new.get("phase")=="deep-bmc":
            trace = json.loads(new["certificate"])
            if new["status"]!=report.V or trace["depth"] not in {p[0] for p in choices[h]}:
                raise ValueError("unexplained deep trace")
        if choices[h]:
            depth = json.loads(new["certificate"])["depth"] if new["status"]==report.V else ""
            w.writerow([h,info[h]["input"],json.dumps(choices[h]),int(h in errors),
                        base["status"],new["status"],new.get("phase",""),depth])
    path = folder/"eligible.csv"
    if write:
        path.write_text(f.getvalue())
    elif f.getvalue()!=path.read_text():
        raise ValueError("changed eligibility")
    print("Eligible",sum(bool(x) for x in choices.values()),"of",len(choices))


if __name__=="__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("folder",type=Path)
    p.add_argument("--workers",type=int,default=4)
    p.add_argument("--write",action="store_true")
    a = p.parse_args()
    table(a.folder,a.workers,a.write)
