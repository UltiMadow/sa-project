"""Matched location and context probes plus same-stream local clause checks."""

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


from time import monotonic,process_time
from types import SimpleNamespace


def net_probe(path):
    """Attach existing timers without changing the E3/E4 caches or budgets."""
    from chc_netbsd_probe import Recorder,digest,ms
    from loopinv import chc,contexts,locations,local_or,ranked,verify

    class Timer(Recorder):
        def syntax(self,fn,*args,**kwargs):
            return self.timed(self.cert,"syntax",fn,*args,**kwargs)

        def certificate(self,fn,*args,**kwargs):
            return super().certificate(lambda *a:fn(*a,**kwargs),*args)

    def emit(event,**data):
        with path.open("a") as f:
            print(json.dumps(dict(event=event,**data),separators=(",",":")),file=f)

    synth,focus = verify.synthesize,ranked.attempt
    attempt,refine = contexts.attempt,contexts.refine
    original = chc.Program.check_invariant
    local = local_or.select_local
    where = locations.attempt
    calls = dict(location=0,local=0)
    probe = None

    def early(*args,**kwargs):
        r = synth(*args,**kwargs)
        emit("ice",rounds=r.rounds)
        return r

    def location(*args,**kwargs):
        calls["location"] += 1
        return where(*args,**kwargs)

    def choose(*args,**kwargs):
        calls["local"] += 1
        return local(*args,**kwargs)

    def rank(*args,**kwargs):
        result = focus(*args,**kwargs)
        emit("ranked",**args[-1])
        return result

    def inside(loop,history,budget,stats,progress,**kwargs):
        nonlocal probe
        probe = Timer(budget,progress,"trace")
        probe.meta.update(start_ms=probe.left(),ceiling_ms=ms(progress.ceiling-monotonic()),
                          caches=kwargs,calls=calls)
        probe.hooks()
        cpu = process_time()
        try:
            return refine(loop,history,budget,stats,progress,**kwargs)
        finally:
            probe.meta.update(cpu_ms=ms(process_time()-cpu),end_ms=probe.left(),
                              unused_ms=ms(progress.ceiling-budget.deadline))
            probe.restore()

    def context(loop,history,parent,stats,**kwargs):
        result = attempt(loop,history,parent,stats,**kwargs)
        emit("context",stats=stats,meta=probe.meta,steps=probe.steps,cert=probe.cert,
             changes=probe.changes,error=probe.error,history=digest(history),
             seed=digest(probe.seed_data),path=digest(probe.samples),
             candidate=digest(probe.text) if probe.text else "")
        return result

    def final(*args,**kwargs):
        start = monotonic()
        try:
            return original(*args,**kwargs)
        finally:
            emit("rules",ms=ms(monotonic()-start))

    verify.synthesize = early
    locations.attempt = location
    local_or.select_local = choose
    ranked.attempt = rank
    contexts.refine = inside
    contexts.attempt = context
    chc.Program.check_invariant = final


def worker(label,method,pkg,path,limit):
    sys.path[:0] = [str(pkg.parent),str(Path(__file__).resolve().parent)]
    import chc_layers
    if label=="hola":
        import chc_mask_study
        return chc_mask_study.worker(method,pkg,path,limit)
    if label!="netbsd":
        raise ValueError("unknown probe")
    net_probe(path.with_suffix(".jsonl"))
    return chc_layers.worker(method,pkg,path,limit)


def one(item):
    from .chc_local import base,pairs
    label,h,cpu,t,m,raw,pkg = item
    os.sched_setaffinity(0,{cpu})
    if os.sched_getaffinity(0)!={cpu}:
        raise ValueError("wrong diagnostic affinity")
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp)/"input.smt2"
        path.write_bytes(raw)
        cmd = ["prlimit","--core=0",f"--as={base.LIMIT_AS}","--",sys.executable,"-I","-B",
               Path(__file__).resolve(),"--worker",label,m,pkg,path,str(base.LIMIT_MS)]
        t0 = pairs.cpu_seconds()
        row = base.measure(cmd,"quadratic",tmp)
        cpu_ms = round(1000*(pairs.cpu_seconds()-t0),4)
        row.pop("method")
        if row["status"] not in ("TIMEOUT","PROVED","UNKNOWN"):
            raise RuntimeError(row["reason"])
        for line in path.with_suffix(".jsonl").read_text().splitlines():
            event = json.loads(line)
            row[event.pop("event")] = event
        key = "location" if label=="hola" else "context"
        if key not in row:
            raise ValueError("missing "+key+" trace")
        return dict(sha256=h,trial=t,cpu=cpu,arm=m,cpu_ms=cpu_ms,**row)


def capture(h,raw):
    """Read actual append-only masks in an extra, unscored development run."""
    from loopinv import local_or,locations,verify
    from loopinv.chc import parse_chc

    loop = parse_chc(raw.decode(),timeout_ms=30000).loop
    choose = local_or.select_local
    select = locations.LocationMasks.select
    bank = None
    sizes,local = [],[]

    def observe(b,log):
        nonlocal bank
        if bank is not None and bank is not b:
            raise ValueError("multiple banks")
        bank = b
        log.append((len(b.pos),len(b.neg),len(b.edges)))

    def single(b,budget):
        observe(b,sizes)
        return select(b,budget)

    def pair(b,budget,stats):
        observe(b,local)
        return choose(b,budget,stats)

    with patch.object(locations.LocationMasks,"select",single),patch.object(local_or,"select_local",pair):
        verify.solve(loop,verify.INCREMENTAL_LOCAL,timeout_ms=10000)
    if not sizes:
        raise ValueError("no location learning")
    # If this run closed before switching, exercise the local selector offline
    # on the final 32 observed prefixes. Never label this a real fallback.
    counts = local or sizes[-32:]
    p,n,e = counts[-1]
    layout = [[offset,size,len(extra),len(b.constants)] for offset,size,extra,b in bank.blocks.values()]
    return dict(input=h,natural=bool(local),size=bank.size,blocks=layout,counts=counts,
                pos=list(map(hex,bank.pos[:p])),neg=list(map(hex,bank.neg[:n])),
                edges=[(hex(a),hex(b)) for a,b in bank.edges[:e]])


def compare(trace):
    from loopinv.ice import Budget
    from loopinv.local_or import OrderedSeparators
    from loopinv.incremental_local import IncrementalLocal

    pos,neg = ([int(v,16) for v in trace[k]] for k in ("pos","neg"))
    edges = [(int(a,16),int(b,16)) for a,b in trace["edges"]]
    blocks = {i:(o,s,range(extra),SimpleNamespace(constants=range(w)))
              for i,(o,s,extra,w) in enumerate(trace["blocks"])}
    def new():
        return SimpleNamespace(size=trace["size"],blocks=blocks,pos=[],neg=[],edges=[],forced=set())
    a,b = new(),new()
    budget = Budget(120000)
    fast = None
    for i,(p,n,e) in enumerate(trace["counts"]):
        for bank in (a,b):
            bank.pos.extend(pos[len(bank.pos):p])
            bank.neg.extend(neg[len(bank.neg):n])
            bank.edges.extend(edges[len(bank.edges):e])
        times = [0,0]
        for mode in ((1,0) if i%2 else (0,1)):
            t = perf_counter_ns()
            if mode:
                if fast is None:
                    fast = IncrementalLocal(b,budget)
                actual = fast.select(repair_stats={})
            else:
                full = OrderedSeparators(a,budget)
                expected = full.select(repair_stats={})
            times[mode] = perf_counter_ns()-t
        if actual!=expected or fast.seen!=set(full.required):
            raise ValueError("different local clauses or closure")
        yield dict(round=i+1,positives=p,negatives=n,edges=e,choices=actual,
                   full_rows=full.visited,new_rows=fast.visited,reused=fast.reused,
                   full_ns=times[0],incremental_ns=times[1])


def targets():
    from . import chc_local as run
    data,_ = run.history()
    nested, = [h for h,r in data.items() if r["input"].endswith("/nested-while_merged_safe.c-1_000.smt2")]
    return [run.HOLA,nested]


def config(cfg):
    from . import chc_local as run,chc_hola31,chc_mask_study,chc_netbsd_probe
    return dict(cpus=cfg["cpus"],methods=cfg["methods"],frozen=run.COMMIT,trials=run.TRIALS,
                inputs=[run.HOLA,run.NETBSD],pressure=cfg["load"],pressure_trials=2,
                history=targets(),script=run.base.sha(Path(__file__)),
                hooks=[run.base.sha(Path(v.__file__)) for v in (chc_hola31,chc_mask_study,chc_netbsd_probe)])


def study(root,resume):
    from . import chc_local as run
    cfg = json.loads((root/"settings.json").read_text())
    cpus = cfg["cpus"]
    dev = dict(run.chc26.load_dev())
    info = root/"probe.json"
    if info.exists():
        if not resume or json.loads(info.read_text())!=config(cfg):
            raise ValueError("changed probe setup")
    else:
        info.write_text(json.dumps(config(cfg),indent=2)+"\n")
    with (run.pinned.package(commit=run.COMMIT,source_sha256=run.SOURCE) as frozen,
          run.pairs.bench.snapshot(run.E4) as current,
          ProcessPoolExecutor(max(len(cpus),len(cfg["load"])),mp_context=get_context("spawn")) as pool):
        pkgs = {run.E3:frozen,run.E4:current}
        if run.config(pkgs,cpus,cfg["load"])!=cfg:
            raise ValueError("snapshots differ from main study")
        for name,h,group,trials in (("hola",run.HOLA,cpus,run.TRIALS),
                                    ("netbsd",run.NETBSD,cpus,run.TRIALS),
                                    ("pressure",run.NETBSD,cfg["load"],2)):
            plan = list(run.waves(group))[:trials]
            label = "hola" if h==run.HOLA else "netbsd"
            path = root/(name+".jsonl")
            done = []
            if path.exists():
                done = [json.loads(line) for line in path.read_text().splitlines()]
                expected = [(h,c,t,m) for batch in plan for c,t,ms in batch for m in ms]
                actual = [(r["sha256"],r["cpu"],r["trial"],r["arm"]) for r in done]
                if not resume or len(done)%(2*len(group)) or actual!=expected[:len(done)]:
                    raise ValueError("incomplete diagnostic batch")
            with path.open("a") as f:
                for batch in plan[len(done)//(2*len(group)):]:
                    waves = []
                    for i in range(2):
                        jobs = [(label,h,c,t,ms[i],dev[h],pkgs[ms[i]]) for c,t,ms in batch]
                        waves.append(list(pool.map(one,jobs)))
                    for pair in zip(*waves,strict=True):
                        for r in pair:
                            print(json.dumps(r,separators=(",",":")),file=f)
                    f.flush()
                    print(name,"timing batch",batch[0][1],flush=True)
    dest = root/"history.json.gz"
    if not (resume and dest.exists()):
        traces = [capture(h,dev[h]) for h in targets()]
        for trace in traces:
            trace["rows"] = list(compare(trace))
            print("Matched",len(trace["rows"]),"prefixes",trace["input"],trace["natural"],flush=True)
        content = json.dumps(traces,separators=(",",":")).encode()
        with dest.open("xb") as f:
            f.write(gzip.compress(content,mtime=0))


if __name__=="__main__":
    if sys.argv[1:2]==["--worker"]:
        _,_,label,m,pkg,path,limit = sys.argv
        print(json.dumps(worker(label,m,Path(pkg),Path(path),int(limit))))
    else:
        from . import chc_local
        parser = argparse.ArgumentParser(description=__doc__)
        parser.add_argument("--output",type=Path,default=chc_local.OUT)
        parser.add_argument("--resume",action="store_true")
        args = parser.parse_args()
        study(args.output,args.resume)
