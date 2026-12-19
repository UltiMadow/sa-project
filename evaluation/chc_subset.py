"""Run one development-only cohort using the shared CHC timer."""
import argparse
from pathlib import Path

from .chc_stage import evaluate
from .chc_strong_diagnosis import cohort


def targets(name):
    info, proofs, errors = cohort()
    if name=="multi":
        return {h for h,r in info.items() if r["shape"]=="multi"}
    if name=="gap":
        return {h for h in proofs if info[h]["shape"]=="multi"}
    if name=="errors":
        return errors
    raise ValueError(name)


if __name__=="__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("folder",type=Path)
    p.add_argument("name",choices=("multi","gap","errors"))
    p.add_argument("methods",nargs="+")
    p.add_argument("--workers",type=int,default=16)
    p.add_argument("--limit",type=int,default=10_000)
    args = p.parse_args()
    ids = sorted(targets(args.name))
    print("development subset",args.name,len(ids),flush=True)
    evaluate(args.folder,args.methods,min(len(ids),args.workers),ids=ids,limit=args.limit,resume=True)
