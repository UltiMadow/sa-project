"""Replay the same NetBSD samples through both region encoders, outside solver timing."""

import argparse
import json
from pathlib import Path
from time import perf_counter_ns
from unittest.mock import patch

from . import chc_regions as run


def collect(loop):
    from loopinv import contexts,verify
    pending,sequence = [],[]
    admit,formulas = contexts.Regions.admit,contexts.Regions.formulas

    def observe(bank,point):
        pending.append(list(point))
        return admit(bank,point)

    def boundary(bank,budget):
        if tuple(bank.bits)!=tuple(loop.bool_slots):
            raise ValueError("unexpected Boolean axes")
        sequence.append(pending.copy())
        pending.clear()
        return formulas(bank,budget)

    # No verdict from this extra capture enters the benchmark.
    with (patch.object(contexts.Regions,"admit",observe),
          patch.object(contexts.Regions,"formulas",boundary)):
        verify.solve(loop,run.E2,timeout_ms=10000)
    if not sequence:
        raise ValueError("no observed context path")
    return sequence


def compare(loop,sequence):
    from loopinv.contexts import Regions
    from loopinv.ice import Budget
    banks = [Regions(loop,(),cache_atoms=cached) for cached in (False,True)]
    budget = Budget(60000)
    for i,points in enumerate(sequence):
        for point in points:
            if banks[0].admit(point)!=banks[1].admit(point):
                raise ValueError("different joins")
        pair = [None,None]
        cost = [0,0]
        for j in ((1,0) if i%2 else (0,1)):
            t = perf_counter_ns()
            pair[j] = banks[j].formulas(budget)
            cost[j] = perf_counter_ns()-t
        # Structural equality of both frames, not just agreement on a sample.
        if not all(a.eq(b) for a,b in zip(*pair,strict=True)):
            raise ValueError(f"different formulas in round {i+1}")
        yield dict(points=points,regions=len(banks[0].levels),plain_ns=cost[0],cached_ns=cost[1],
                   equal_frames=2)


def validate(obj,cfg):
    if (obj["target"]!=run.netbsd.TARGET or obj["script"]!=run.base.sha(Path(__file__))
            or obj["solver"]!=cfg["methods"][run.E2]["solver_sha256"]):
        raise ValueError("different encoding study")
    rows = obj["steps"]
    if not 0<len(rows)<=512 or not rows[0]["points"]:
        raise ValueError("empty or invalid path")
    for row in rows:
        if (row["equal_frames"]!=2 or not 1<=row["regions"]<=48
                or min(row["plain_ns"],row["cached_ns"])<=0
                or any(len(point)!=14 or not all(type(v) is int for v in point) for point in row["points"])):
            raise ValueError("invalid encoding data")
    return rows


def study(folder,resume):
    path = folder/"encoding.json"
    cfg = json.loads((folder/"settings.json").read_text())
    if resume and path.exists():
        validate(json.loads(path.read_text()),cfg)
        return
    from loopinv.chc import parse_chc
    source = run.pinned.fingerprint(run.pairs.bench.ROOT/"loopinv")
    if source!=cfg["methods"][run.E2]["solver_sha256"]:
        raise ValueError("solver changed")
    loop = parse_chc(run.netbsd.target().decode(),timeout_ms=30000).loop
    steps = list(compare(loop,collect(loop)))
    obj = dict(target=run.netbsd.TARGET,script=run.base.sha(Path(__file__)),solver=source,steps=steps)
    validate(obj,cfg)
    with path.open("x") as f:
        print(json.dumps(obj,separators=(",",":")),file=f)
    print("Identical current/next formulas across",len(steps),"rounds")


if __name__=="__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output",type=Path,default=run.OUT)
    parser.add_argument("--resume",action="store_true")
    args = parser.parse_args()
    study(args.output,args.resume)
