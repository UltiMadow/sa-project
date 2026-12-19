"""Relearn the mixed development contexts after a recorded collision."""

import argparse
import csv
from pathlib import Path

from . import chc_paths as data


def run(task):
    from loopinv import zone_refinement as zone, chc
    from loopinv.ice import Budget
    h, raw, log, mode = task
    p = chc.parse_chc(raw.decode())
    stats = {}
    proof = zone.attempt(p.loop,log,Budget(3000),stats,mode)
    if proof:
        p.check_invariant(proof[1])
    return dict(sha256=h,mode=mode, proved=int(bool(proof)), stops=stats["halt"],
                restarts=stats.get("restarts",0), rejected=stats.get("rejected",0),
                elapsed_ms=stats["elapsed_ms"], certificate=proof[1] if proof else "")


def main(output,workers):
    tasks = data.dev()
    records = data.read(data.ARCHIVE/"natural.jsonl")
    modes = ("zone-raw","zone-pairs","zone-refine","zone-deep")
    rows = data.parallel(run,[(h,d,records[h]["log"],m) for h,d in sorted(tasks.items()) for m in modes],workers)
    output.parent.mkdir(parents=True,exist_ok=True)
    with output.open("w") as f:
        writer = csv.DictWriter(f,fieldnames=list(rows[0]),lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)
    for mode in modes:
        group = [r for r in rows if r["mode"]==mode]
        print(mode,sum(r["proved"] for r in group),"proofs",sum(r["restarts"]>0 for r in group),
              "started",sum(r["restarts"] for r in group),"restarts")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output",type=Path,default=data.OUT.parent/"fit/relearn.csv")
    parser.add_argument("--workers",type=int,default=8)
    args = parser.parse_args()
    main(args.output,args.workers)
