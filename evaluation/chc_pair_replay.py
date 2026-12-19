"""Differential fit checks on prefixes of the 43 archived dev context histories."""
import argparse
import csv
import io
import json
from pathlib import Path

from loopinv.chc import parse_chc
from loopinv.disjunctions import Separators
from loopinv.guarded import GuardedSearch
from loopinv.ice import Budget,Counterexample
from loopinv.incremental_pairs import IncrementalPairs
from loopinv.provenance import History
from .chc_deep_gap import ROOT,base,chc26,cohort


def check(loop,log,steps=12):
    history = History(loop,log)
    budget = Budget(60000)
    bank = GuardedSearch(loop,(),budget)
    # One fixed exit witness at all prefixes. Implication targets remain conditional.
    samples = [Counterexample("exit",history.bad)]
    samples.extend(Counterexample("initialization",e.point) if e.source is None
                   else Counterexample("preservation",e.source,e.point) for e in history.events)
    live = IncrementalPairs(bank,True,budget)
    fits = fresh_rows = cached_rows = 0
    cuts = sorted({1+(len(samples)-1)*k//steps for k in range(1,steps+1)})
    for end in cuts:
        bank.observe(samples[:end],budget)
        ref = Separators(bank,True,budget)
        left,right = {},{}
        a = ref.select(repair_stats=left)
        b = live.select(repair_stats=right)
        if a!=b or left!=right or set(ref.required)!=set(live.required):
            raise ValueError("incremental fit differs from complete recomputation")
        fits += int(a is not None)
        fresh_rows += ref.visited
        cached_rows += live.visited
    return dict(samples=len(samples),prefixes=len(cuts),fits=fits,original_rows=fresh_rows,
                new_rows=cached_rows,reused=live.reused,scans=live.scans)


def replay(path,write):
    info,_,_,_ = cohort()
    data = ROOT/"paths/natural.jsonl"
    if base.sha(data)!="0516dc02e90f2d472cc065be77491afaf9ba59bb5cc855aca86ed48041bbb081":
        raise ValueError("different context archive")
    inputs = dict(chc26.load_dev())
    rows = []
    for line in data.read_text().splitlines():
        src = json.loads(line)
        h = src["sha256"]
        p = parse_chc(inputs[h].decode())
        rows.append(dict(sha256=h,input=info[h]["input"],**check(p.loop,src["log"])))
    if len(rows)!=43 or len({r["sha256"] for r in rows})!=43:
        raise ValueError("wrong number of cases")
    f = io.StringIO()
    w = csv.DictWriter(f,fieldnames=list(rows[0]),lineterminator="\n")
    w.writeheader()
    w.writerows(rows)
    if write:
        path.write_text(f.getvalue())
    elif f.getvalue()!=path.read_text():
        raise ValueError("changed prefix checks")
    print({key:sum(r[key] for r in rows) for key in list(rows[0])[2:]})


if __name__=="__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("path",type=Path)
    p.add_argument("--write",action="store_true")
    a = p.parse_args()
    replay(a.path,a.write)
