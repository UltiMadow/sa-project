"""Pairwise retest of the historical seven and all changed development verdicts."""

import argparse
import csv
import io
from pathlib import Path

from . import chc_stage as stage, chc_stage_report as report
from .chc_queries import history


def retest(folder, methods, *, run=False, workers=0, trials=2, extra=()):
    info,_,_ = report.cohort()
    config, data = report.read(folder,info)
    if not set(methods)<=data.keys():
        raise ValueError("expected both methods")
    ids = set(data[methods[0]])
    _,focus = history()
    changed = {h for h in ids if len({data[m][h]["status"] for m in methods})>1}
    targets = sorted((focus & ids) | changed | set(extra))
    batches = [data]
    for i in range(trials):
        branch = folder/("repeat"+str(i+1))
        order = list(methods[::-1] if i%2==0 else methods)
        if run:
            stage.evaluate(branch,order,min(len(targets),len(config["cpus"])),ids=targets,resume=True)
        meta, observations = report.read(branch,info)
        if (meta["ids"]!=targets or meta["methods"]!=order or meta["limit_ms"]!=config["limit_ms"]
                or any(meta["source"][m]!=config["source"][m] for m in methods)):
            raise ValueError("retest changed solver or cohort")
        if workers:
            report.replay(observations,workers)
        batches.append(observations)

    buf = io.StringIO()
    writer = csv.writer(buf,lineterminator="\n")
    writer.writerow(["sha256","input","focus","changed","method","solved","observations","wall_ms"])
    for h in targets:
        verdicts = set()
        for m in methods:
            records = [b[m][h] for b in batches]
            outcomes = [r["status"] for r in records]
            solved = [s for s in outcomes if s in (report.P,report.V)]
            verdicts.update(solved)
            writer.writerow([h,info[h]["input"],int(h in focus),int(h in changed),m,len(solved),
                             " ".join(outcomes)," ".join(str(r["elapsed_ms"]) for r in records)])
        if len(verdicts)>1:
            raise ValueError("conflicting decisions")
    output = folder/"retest.csv"
    if run:
        output.write_text(buf.getvalue())
    elif output.read_text()!=buf.getvalue():
        raise ValueError("retest table mismatch")
    print("Checked",len(targets),"inputs,",len(changed),"main changes")


if __name__=="__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("folder",type=Path)
    p.add_argument("methods",nargs=2)
    p.add_argument("--run",action="store_true")
    p.add_argument("--workers",type=int,default=0)
    args = p.parse_args()
    retest(args.folder,args.methods,run=args.run,workers=args.workers)
