"""Summarize both predeclared loads without pooling different CPU counts."""
import argparse
import csv
import json
from pathlib import Path
from statistics import median

from .chc_next import BASE,cohort,select,evaluate
from .chc_deep_gap_report import write_csv


def summarize(folder,method,write,workers):
    info,*_ = cohort()
    ids = select(info,"stress")
    rows = []
    for part,n,trials in ((folder,12,5),(folder/"light",4,2)):
        evaluate(part,method,"stress",workers,trials-1,False)
        for i in range(trials):
            cfg = part if i==0 else part/f"repeat{i}"
            if len(json.loads((cfg/"config.json").read_text())["cpus"])!=n:
                raise ValueError("changed load")
        with (part/"retest.csv").open() as f:
            records = {(r["sha256"],r["method"]):r for r in csv.DictReader(f)}
        for m in (BASE,method):
            all_times = []
            successes = p = v = 0
            for h in ids:
                r = records[h,m]
                statuses = r["observations"].split()
                times = list(map(float,r["wall_ms"].split()))
                if len(times)!=trials or len(statuses)!=trials:
                    raise ValueError("missing trial")
                all_times.extend(times)
                successes += int(r["success"])
                p += statuses.count("PROVED")
                v += statuses.count("VIOLATED")
                rows.append(dict(slots=n,method=m,sha256=h,input=info[h]["input"],trials=trials,
                                 successes=r["success"],observations=r["observations"],
                                 median_ms=round(median(times),2),total_ms=round(sum(times),2)))
            if p+v!=successes:
                raise ValueError("wrong totals")
            print(n,m,p,v,successes,len(all_times),round(sum(all_times)/1000,3))
    write_csv(folder,"stability.csv",rows,write)


if __name__=="__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("folder",type=Path)
    p.add_argument("method")
    p.add_argument("--workers",type=int,default=0)
    p.add_argument("--write",action="store_true")
    a = p.parse_args()
    summarize(a.folder,a.method,a.write,a.workers)
