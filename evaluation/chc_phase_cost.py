"""Attribute matched solver costs by structure. Use the main run, never retests."""

import argparse
import csv
import io
from pathlib import Path
from statistics import mean,median

from .chc_stage_report import read,cohort,stats,solved,P,V


def rows(info,first,second,limit):
    if first.keys()!=second.keys():
        raise ValueError("unequal cohorts")
    for shape in ("multi","mixed","integer","all"):
        keys = {h for h in first if shape=="all" or info[h]["shape"]==shape}
        if not keys:
            continue
        a,b = ({h:records[h] for h in keys} for records in (first,second))
        common = sorted(solved(a)&solved(b))
        delta = [(a[h]["elapsed_ms"]-b[h]["elapsed_ms"])/1000 for h in common]
        left,right = stats(a,info,limit),stats(b,info,limit)
        yield dict(shape=shape,n=len(keys),p_before=left["proved"],p_after=right["proved"],
                   p_gain=len(solved(b,P)-solved(a,P)),p_loss=len(solved(a,P)-solved(b,P)),
                   v_before=left["violated"],v_after=right["violated"],
                   v_gain=len(solved(b,V)-solved(a,V)),v_loss=len(solved(a,V)-solved(b,V)),
                   seconds_before=round(left["wall"],3),seconds_after=round(right["wall"],3),
                   common=len(delta),faster=sum(x>0 for x in delta),slower=sum(x<0 for x in delta),
                   saved_seconds=round(sum(delta),3),median_saved_ms=round(1000*median(delta),2) if delta else "",
                   mean_saved_ms=round(1000*mean(delta),2) if delta else "",
                   scc=sum("component summaries" in r["reason"] for r in b.values()),
                   partitions=sum("local partitions" in r["reason"] for r in b.values()))


def compare(folder,write=False):
    info,_,_ = cohort()
    cfg,data = read(folder,info)
    first,second = cfg["methods"]
    results = list(rows(info,data[first],data[second],cfg["limit_ms"]))
    buf = io.StringIO()
    writer = csv.DictWriter(buf,fieldnames=list(results[0]),lineterminator="\n")
    writer.writeheader()
    writer.writerows(results)
    path = folder/"cost.csv"
    if write:
        path.write_text(buf.getvalue())
    elif buf.getvalue()!=path.read_text():
        raise ValueError("inconsistent paired costs")
    print(buf.getvalue())


if __name__=="__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("folder",type=Path)
    p.add_argument("--write",action="store_true")
    args = p.parse_args()
    compare(args.folder,args.write)
