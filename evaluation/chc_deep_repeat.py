"""Repeat changed pairs, the historical seven, prior stable regressions and both dev misses."""
import argparse
import csv
from pathlib import Path

from .chc_deep_curve import METHODS
from .chc_stage_repeat import retest
from .chc_strong_diagnosis import cohort


def focus():
    _,_,errors = cohort()
    counts = {}
    path = Path(__file__).resolve().parents[1]/"benchmarks/chc26/balanced/retest.csv"
    with path.open() as f:
        for row in csv.DictReader(f):
            counts.setdefault(row["sha256"],set()).add(int(row["solved"]))
    return set(errors)|{h for h,r in counts.items() if r=={0,3}}


if __name__=="__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("folder",type=Path)
    p.add_argument("--workers",type=int,default=0)
    p.add_argument("--run",action="store_true")
    args = p.parse_args()
    retest(args.folder,METHODS,extra=focus(),workers=args.workers,run=args.run)
