"""Matched HOLA/31 timing probes and identical-history selection microbenchmark."""

import argparse
from concurrent.futures import ProcessPoolExecutor
import gzip
import json
from multiprocessing import get_context
import os
from pathlib import Path
import sys
import tempfile
from time import perf_counter_ns
from unittest.mock import patch


def worker(method,pkg,path,limit):
    # Reuse the original timing hooks with the requested profile. Neither
    # diagnostic intervention (more time or fewer backward rounds) is active.
    sys.path[:0] = [str(pkg.parent),str(Path(__file__).resolve().parent)]
    import chc_layers
    import chc_hola31
    from loopinv import verify
    if method not in verify.ELASTIC_PROFILES:
        raise ValueError("invalid mask profile")
    original = chc_layers.worker

    def dispatch(_old_method,package,source,timeout):
        return original(method,package,source,timeout)

    with patch.object(chc_layers,"worker",dispatch):
        return chc_hola31.worker("trace",pkg,path,limit)


def one(item):
    from .chc_incremental import HOLA,base,pairs
    cpu,t,m,raw,pkg = item
    os.sched_setaffinity(0,{cpu})
    if os.sched_getaffinity(0)!={cpu}:
        raise ValueError("wrong diagnostic affinity")
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp)/"input.smt2"
        path.write_bytes(raw)
        cmd = ["prlimit","--core=0",f"--as={base.LIMIT_AS}","--",sys.executable,"-I","-B",
               Path(__file__).resolve(),"--worker",m,pkg,path,str(base.LIMIT_MS)]
        t0 = pairs.cpu_seconds()
        row = base.measure(cmd,"quadratic",tmp)
        cpu_ms = round(1000*(pairs.cpu_seconds()-t0),4)
        row.pop("method")
        if row["status"] not in ("TIMEOUT","PROVED","UNKNOWN"):
            raise RuntimeError(row["reason"])
        for line in path.with_suffix(".jsonl").read_text().splitlines():
            event = json.loads(line)
            row[event.pop("event")] = event
        if "location" not in row:
            raise ValueError("missing location trace")
        return dict(sha256=HOLA,trial=t,cpu=cpu,arm=m,cpu_ms=cpu_ms,**row)


def capture(raw):
    """Collect every prefix seen by the mask learner in one extra E3 run."""
    from loopinv import locations,verify
    from loopinv.chc import parse_chc

    loop = parse_chc(raw.decode(),timeout_ms=30000).loop
    learn = locations.LocationMasks.select
    bank = None
    sizes = []

    def observe(self,budget):
        nonlocal bank
        if bank is not None and bank is not self:
            raise ValueError("unexpected second location bank")
        bank = self
        sizes.append((len(self.pos),len(self.neg),len(self.edges)))
        return learn(self,budget)

    with patch.object(locations.LocationMasks,"select",observe):
        verify.solve(loop,verify.INCREMENTAL_MASKS,timeout_ms=10000)
    if not sizes:
        raise ValueError("no location mask prefixes")
    # Select switches permanently to local disjunctions on failure. Only
    # retain the stream actually read by the conjunctive learner.
    p,n,e = sizes[-1]
    return dict(size=bank.size,counts=sizes,pos=list(map(hex,bank.pos[:p])),
                neg=list(map(hex,bank.neg[:n])),
                edges=[(hex(a),hex(b)) for a,b in bank.edges[:e]])


def compare(trace):
    """Keep Z3 and formula construction out of the mask-only measurements."""
    from loopinv.ice import Budget
    from loopinv.masks import viable_mask
    from loopinv.guarded import repair
    from loopinv.incremental_masks import IncrementalSelector

    pos = [int(v,16) for v in trace["pos"]]
    neg = [int(v,16) for v in trace["neg"]]
    edges = [(int(a,16),int(b,16)) for a,b in trace["edges"]]
    size = trace["size"]
    selector = IncrementalSelector(size)
    budget = Budget(120000)
    full = (1<<size)-1
    for i,(p,n,e) in enumerate(trace["counts"]):
        args = pos[:p],neg[:n],edges[:e],budget
        times = [0,0]
        for mode in ((1,0) if i%2 else (0,1)):
            start = perf_counter_ns()
            if mode:
                actual = selector.select(*args)
            else:
                live = viable_mask(full,*args)
                expected = None if live is None else repair(live,*args[1:])
            times[mode] = perf_counter_ns()-start
        if actual!=expected or (None if selector.impossible else selector.live)!=live:
            raise ValueError(f"incremental selector diverged in round {i+1}")
        yield dict(round=i+1,positives=p,negatives=n,edges=e,
                   live=live.bit_count() if live is not None else None,
                   selected=hex(actual) if actual is not None else None,
                   visits=selector.edge_visits,reused=selector.reused,scanned=selector.filters,
                   full_ns=times[0],incremental_ns=times[1])


def light_cpus(cfg):
    # Exploratory low-load follow-up. Keep every second CPU from the main pool.
    return cfg["cpus"][::2]


def config(cfg):
    from . import chc_incremental as run,chc_hola31
    return dict(input=run.HOLA,script=run.base.sha(Path(__file__)),cpus=cfg["cpus"],
                hook=run.base.sha(Path(chc_hola31.__file__)),trials=run.TRIALS,
                methods=cfg["methods"],frozen=run.COMMIT,light=light_cpus(cfg))


def study(root,resume):
    from . import chc_incremental as run
    cfg = json.loads((root/"settings.json").read_text())
    cpus = cfg["cpus"]
    raw = dict(run.chc26.load_dev())[run.HOLA]
    info,path = root/"probe.json",root/"probe.jsonl"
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
    with (run.pinned.package(commit=run.COMMIT,source_sha256=run.SOURCE) as frozen,
          run.pairs.bench.snapshot(run.E3) as current,
          ProcessPoolExecutor(len(cpus),mp_context=get_context("spawn")) as pool,
          path.open("a") as f):
        pkgs = {run.E2:frozen,run.E3:current}
        if run.config(pkgs,cpus,cfg["load"])!=cfg:
            raise ValueError("snapshots differ from main study")
        for batch in plan[len(done)//(2*len(cpus)):]:
            waves = []
            for i in range(2):
                jobs = [(cpu,t,ms[i],raw,pkgs[ms[i]]) for cpu,t,ms in batch]
                waves.append(list(pool.map(one,jobs)))
            for pair in zip(*waves,strict=True):
                for r in pair:
                    print(json.dumps(r,separators=(",",":")),file=f)
            f.flush()
            print("HOLA/31 timing batch",batch[0][1],flush=True)
        run.slots(root/"light.csv",light_cpus(cfg),raw,pkgs,resume)
    dest = root/"history.json.gz"
    if not (resume and dest.exists()):
        trace = capture(raw)
        trace["rows"] = list(compare(trace))
        trace["input"] = run.HOLA
        content = json.dumps(trace,separators=(",",":")).encode()
        with dest.open("xb") as f:
            f.write(gzip.compress(content,mtime=0))
        print("Matched",len(trace["rows"]),"prefixes")


if __name__=="__main__":
    if sys.argv[1:2]==["--worker"]:
        _,_,m,pkg,path,limit = sys.argv
        print(json.dumps(worker(m,Path(pkg),Path(path),int(limit))))
    else:
        from . import chc_incremental
        p = argparse.ArgumentParser(description=__doc__)
        p.add_argument("--output",type=Path,default=chc_incremental.OUT)
        p.add_argument("--resume",action="store_true")
        args = p.parse_args()
        study(args.output,args.resume)
