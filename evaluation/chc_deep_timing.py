"""Check for stalled timers in paired runs without removing individual cases."""
import argparse
import csv
import io
from pathlib import Path

from .chc_stage_report import read,cohort


def stats(records,limit):
    excess = [r["cpu_ms"]-r["elapsed_ms"] for r in records.values()]
    decisions = [r for r in records.values() if r["status"] in ("PROVED","VIOLATED")]
    return dict(total=len(records),decisions=len(decisions),
                late_decisions=sum(r["cpu_ms"]>limit for r in decisions),
                over_limit=sum(r["cpu_ms"]>limit for r in records.values()),
                excess_100ms=sum(x>100 for x in excess),excess_1s=sum(x>1000 for x in excess),
                worst_excess_ms=round(max(0.,max(excess)),3))


def audit(folder,write):
    info,_,_ = cohort()
    buf = io.StringIO()
    writer = None
    reference,data = read(folder,info)
    for name,path in (("interrupted",folder/"interrupted"),("rerun",folder)):
        cfg,rows = read(path,info)
        if cfg!=reference or cfg["ids"]!="dev" or cfg["limit_ms"]!=10000:
            raise ValueError("different paired runs")
        # The process monitor caps wall time even when it was delayed killing
        # a timed-out subprocess. Drop the entire pair only for sensitivity.
        affected = {h for r in rows.values() for h,v in r.items() if v["cpu_ms"]>v["elapsed_ms"]+100}
        for m,values in rows.items():
            if any({values[h]["status"],data[m][h]["status"]}=={"PROVED","VIOLATED"} for h in info):
                raise ValueError("conflicting certificates")
            item = dict(batch=name,method=m,**stats(values,cfg["limit_ms"]))
            item.update(flagged_pairs=len(affected),
                        other_proofs=sum(v["status"]=="PROVED" for h,v in values.items() if h not in affected),
                        other_errors=sum(v["status"]=="VIOLATED" for h,v in values.items() if h not in affected))
            if writer is None:
                writer = csv.DictWriter(buf,fieldnames=list(item),lineterminator="\n")
                writer.writeheader()
            writer.writerow(item)
    path = folder/"timing.csv"
    if write:
        path.write_text(buf.getvalue())
    elif path.read_text()!=buf.getvalue():
        raise ValueError("changed timing check")
    print(buf.getvalue())


if __name__=="__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("folder",type=Path)
    p.add_argument("--write",action="store_true")
    a = p.parse_args()
    audit(a.folder,a.write)
