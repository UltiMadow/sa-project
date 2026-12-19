"""Small generated CHCs to isolate the guesses and unrestricted fallback.

These are mechanism tests. Do not merge these data with benchmark verdicts.
"""
import argparse
import csv
import io
from pathlib import Path

from loopinv.bmc import Unrolling
from loopinv.chc import parse_chc
from loopinv.deep_probe import probe
from loopinv.guided import guided_bmc
from loopinv.ice import Budget


def instance(kind,n,k,safe):
    guard = f"({'<' if safe else '<='} i {n})"
    if kind=="pulse":
        return f"""
(declare-fun R (Int Int Bool) Bool)
(assert (R 0 0 true))
(assert (forall ((i Int)(j Int)(b Bool)(c Bool))
  (=> (and (R i j b) {guard} (<= j {k}))
      (R (+ i 1) (ite b (+ j 1) 0) c))))
(assert (forall ((i Int)(j Int)(b Bool)) (=> (and (R i j b) (> i {n})) false)))
"""
    # The stutter rule lets an error be witnessed later, except in the dead-end
    # version where every transition from a reachable state advances i.
    source = f"(and (R i) (> i {n}))" if kind=="stutter" else "(and (R i) (< i 0))"
    return f"""
(declare-fun R (Int) Bool)
(declare-fun S (Int) Bool)
(assert (R 0))
(assert (forall ((i Int)) (=> (and (R i) {guard}) (R (+ i 1)))))
(assert (forall ((i Int)) (=> {source} (R i))))
(assert (forall ((i Int)) (=> (and (R i) (= i {n})) (S i))))
(assert (forall ((i Int)) (=> (and (R i) (> i {n})) false)))
(assert (forall ((i Int)) (=> (and (S i) (< i 0)) false)))
"""


def trial(kind,n,k,safe):
    p = parse_chc(instance(kind,n,k,safe))
    if safe:
        p.check_invariant(f"x0 >= 0 and x0 <= {n}")
    prefix = Unrolling(p.loop)
    if prefix.search(16,Budget(3000)) is not None:
        raise ValueError("expected a long path")
    guesses = []
    trace = probe(p.loop,None,Budget(10000),guesses)
    if trace:
        p.check_trace(trace)
        if safe:
            raise ValueError("spurious counterexample")
    # Even if a guess succeeded, independently find the shortest concrete path.
    r = guided_bmc(p.loop,(),"plain",prefix_search=prefix,max_depth=n+1,timeout_ms=10000)
    if safe:
        if r["status"]!="UNKNOWN" or r["last_unsat"]!=n+1:
            raise ValueError((kind,n,r["reason"],r["last_unsat"]))
    else:
        if r["depth"]!=n+1:
            raise ValueError((kind,n,r["reason"],r["last_unsat"]))
        p.check_trace(r["trace"])
    return dict(kind=kind,n=n,threshold=k if kind=="pulse" else "",safe=int(safe),
                guessed=" ".join(str(g["depth"]) for g in guesses),
                restricted_depth=trace["depth"] if trace else "",resumed_after=r["resumed_unsat"],
                bmc_checks=r["plain_queries"],first_error=r["depth"] or "")


def compare(folder,write=False):
    rows = [trial(kind,n,k,safe) for kind in ("pulse","stutter","dead-end")
            for n,k in (((72,4),(96,6),(128,8)) if kind=="pulse" else ((20,0),(28,0),(36,0)))
            for safe in (False,True)]
    f = io.StringIO()
    w = csv.DictWriter(f,fieldnames=list(rows[0]),lineterminator="\n")
    w.writeheader()
    w.writerows(rows)
    path = folder/"examples.csv"
    if write:
        path.write_text(f.getvalue())
    elif f.getvalue()!=path.read_text():
        raise ValueError("example results differ")
    print(f.getvalue())


if __name__=="__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("folder",type=Path)
    p.add_argument("--write",action="store_true")
    args = p.parse_args()
    compare(args.folder,args.write)
