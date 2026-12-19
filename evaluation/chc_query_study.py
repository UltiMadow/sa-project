"""HOLA/31 timing runs and matched edge queries on two fixed candidate histories."""

import argparse
from concurrent.futures import ProcessPoolExecutor
import gzip
import json
from multiprocessing import get_context
from pathlib import Path
from time import perf_counter_ns
from types import SimpleNamespace
from unittest.mock import patch

import z3

from . import chc_queries as run, chc_mask_study as probe, chc_hola31
from .chc_queries import E4,E5,METHODS,HOLA,base,pinned
from loopinv import locations,verify
from loopinv.chc import parse_chc
from loopinv.edge_queries import EdgeQueries
from loopinv.ice import Budget

ARMS = ("fresh","persistent","cached")


def key(sample):
    return None if sample is None else [None if v is None else v[0] for v in sample]


def capture(raw,profile):
    """Observe the candidate sequence, never the final certificate or affine seeding."""
    loop = parse_chc(raw.decode(),timeout_ms=30000).loop
    rounds = []
    learn = locations.LocationMasks.learn
    violation = locations.violation
    graph = None

    def record(g,inv,budget,**kwargs):
        if g is not graph:
            raise ValueError("unexpected query graph")
        result = violation(g,inv,budget,**kwargs)
        rounds.append((dict(inv),key(result)))
        return result

    def train(bank,*args,**kwargs):
        nonlocal graph
        graph = bank.graph
        with patch.object(locations,"violation",record):
            return learn(bank,*args,**kwargs)

    with patch.object(locations.LocationMasks,"learn",train):
        verify.solve(loop,profile,timeout_ms=10000)
    if not rounds:
        raise ValueError("no location queries")
    live = list(graph.live)
    return dict(input=HOLA,profile=profile,x=[str(x) for x in graph.x],y=[str(x) for x in graph.y],
                live=live,edges=[[i,j,f.sexpr()] for (i,j),f in graph.edges.items()],
                candidates=[dict(inv=[inv[i].sexpr() for i in live],failed=k) for inv,k in rounds])


def decode(trace):
    x,y = (tuple(map(z3.Int,trace[k])) for k in ("x","y"))
    decls = {str(v):v for v in x+y}
    nodes = trace["live"]
    if (trace["input"]!=HOLA or len(decls)!=len(x)+len(y) or len(x)!=len(y)
            or len(set(nodes))!=len(nodes) or None in nodes or not 0<len(trace["candidates"])<=512):
        raise ValueError("invalid candidate history")

    def parse(text):
        expr, = z3.parse_smt2_string("(assert "+text+")",decls=decls)
        return expr

    edges = {}
    for i,j,body in trace["edges"]:
        if (i,j) in edges or any(k is not None and k not in nodes for k in (i,j)):
            raise ValueError("invalid query edge")
        edges[i,j] = parse(body)
    graph = SimpleNamespace(x=x,y=y,edges=edges)
    for r in trace["candidates"]:
        inv = dict(zip(nodes,map(parse,r["inv"]),strict=True))
        yield graph,inv,r["failed"]


def check_witness(graph,inv,sample):
    """Independently pin all model coordinates, including unconstrained slots."""
    if sample is None:
        return
    src,dst = sample
    i,j = key(sample)
    solver = z3.Solver()
    solver.add(graph.edges[i,j])
    if src is not None:
        solver.add(inv[i],*(v==n for v,n in zip(graph.x,src[1],strict=True)))
    if dst is not None:
        solver.add(z3.Not(locations.rename(inv[j],graph.x,graph.y)),
                   *(v==n for v,n in zip(graph.y,dst[1],strict=True)))
    if solver.check()!=z3.sat:
        raise ValueError("invalid counterexample")


def compare(trace):
    """Rotate order and isolate query time. No solver state crosses arms."""
    streams = {}
    for i,(graph,inv,failed) in enumerate(decode(trace)):
        if not streams:
            for name in ARMS:
                engine = None if name=="fresh" else EdgeQueries(graph,{})
                streams[name] = engine,Budget(120000)
        result = dict(round=i+1,failed=failed)
        witnesses = []
        for j in range(len(ARMS)):
            name = ARMS[(i+j)%len(ARMS)]
            engine,budget = streams[name]
            if name=="persistent":
                engine.valid.clear()  # retain solvers and renaming, disable UNSAT hits
            count = budget.queries["verification"]
            start = perf_counter_ns()
            sample = locations.violation(graph,inv,budget,teacher=engine)
            result[name+"_ns"] = perf_counter_ns()-start
            result[name+"_checks"] = budget.queries["verification"]-count
            if key(sample)!=failed:
                raise ValueError(f"first failing edge differs in round {i+1}")
            witnesses.append(sample)
        for sample in witnesses:
            check_witness(graph,inv,sample)
        result["witnesses"] = witnesses
        result["different_model"] = int(witnesses[0]!=witnesses[2])
        if (result["persistent_checks"]!=result["fresh_checks"]
                or result["cached_checks"]>result["fresh_checks"]):
            raise ValueError("invalid query count")
        yield result


def config(cfg):
    return dict(input=HOLA,script=base.sha(Path(__file__)),cpus=cfg["cpus"],
                hooks=[base.sha(Path(v.__file__)) for v in (chc_hola31,probe)],
                trials=run.TRIALS,methods=cfg["methods"],frozen=run.COMMIT)


def study(root,resume):
    cfg = json.loads((root/"settings.json").read_text())
    cpus = cfg["cpus"]
    raw = dict(run.chc26.load_dev())[HOLA]
    info,path = root/"probe.json",root/"hola.jsonl"
    plan = list(run.waves(cpus))
    done = []
    if info.exists():
        if not resume or json.loads(info.read_text())!=config(cfg):
            raise ValueError("changed probe setup")
        done = [json.loads(line) for line in path.read_text().splitlines()]
        expected = [(c,t,m) for batch in plan for c,t,ms in batch for m in ms]
        if (len(done)%(2*len(cpus)) or
                [(r["cpu"],r["trial"],r["arm"]) for r in done]!=expected[:len(done)]):
            raise ValueError("incomplete diagnostic batch")
    elif path.exists():
        raise ValueError("missing diagnostic settings")
    else:
        info.write_text(json.dumps(config(cfg),indent=2)+"\n")
    with (pinned.package(commit=run.COMMIT,source_sha256=run.SOURCE) as frozen,
          run.pairs.bench.snapshot(E5) as current,
          ProcessPoolExecutor(len(cpus),mp_context=get_context("spawn")) as pool,
          path.open("a") as f):
        pkgs = {E4:frozen,E5:current}
        if run.config(pkgs,cpus,cfg["load"])!=cfg:
            raise ValueError("snapshots differ from main study")
        for batch in plan[len(done)//(2*len(cpus)):]:
            waves = []
            for i in range(2):
                jobs = [(cpu,t,ms[i],raw,pkgs[ms[i]]) for cpu,t,ms in batch]
                waves.append(list(pool.map(probe.one,jobs)))
            for pair in zip(*waves,strict=True):
                for r in pair:
                    print(json.dumps(r,separators=(",",":")),file=f)
            f.flush()
            print("HOLA/31 timing batch",batch[0][1],flush=True)
    dest = root/"history.json.gz"
    if not (resume and dest.exists()):
        traces = [capture(raw,m) for m in METHODS]
        for trace in traces:
            trace["rows"] = list(compare(trace))
            print("Matched",trace["profile"],len(trace["rows"]),"rounds",flush=True)
        with dest.open("xb") as f:
            f.write(gzip.compress(json.dumps(traces,separators=(",",":")).encode(),mtime=0))


if __name__=="__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--output",type=Path,default=run.OUT)
    p.add_argument("--resume",action="store_true")
    args = p.parse_args()
    study(args.output,args.resume)
