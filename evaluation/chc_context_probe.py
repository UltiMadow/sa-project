"""Instrument first-conflict reuse on the 47 preselected development inputs."""
import argparse
from collections import Counter
import csv
import json
import os
from pathlib import Path
import sys
import tempfile
from time import monotonic

METHODS = ["incremental-pairs","context-reuse"]


def order(i):
    return METHODS[::-1] if i%2 else METHODS


def probe(package,path,method):
    sys.path.insert(0,str(package.parent))
    from loopinv import verify,chc,ice,zone_refinement as zone,disjunctions as pairs
    from loopinv.incremental_pairs import IncrementalPairs
    if Path(verify.__file__).parent!=package:
        raise ValueError("wrong package")
    wall = ice.Budget(10000)
    program = chc.load_chc(path,budget=wall)
    times = Counter()
    restarts,filters = [],[]

    def measure(owner,name,tag):
        fn = getattr(owner,name)
        def timed(*args,**kw):
            start = monotonic()
            try:
                return fn(*args,**kw)
            finally:
                elapsed = (monotonic()-start)*1000
                times[tag] += elapsed
                if tag=="restart":
                    stats = args[3]
                    restarts.append([stats.get("rounds",0),stats.get("stop","interrupted"),round(elapsed,2)])
                if tag=="filter":
                    stats = args[5]
                    filters.append([args[3],len(args[2]),stats.get("probes",0),round(elapsed,2)])
        setattr(owner,name,timed)

    measure(IncrementalPairs,"select","fit")
    measure(zone,"refine","restart")
    measure(zone,"spurious","path")
    measure(zone,"filter_reachable","filter")
    original = pairs.attempt

    class Done(Exception):
        pass

    def stop(*a,**kw):
        _,stats,_ = original(*a,**kw)
        print(json.dumps(dict(bits=len(program.loop.bool_slots),stats=stats,
                              times={k:round(v,3) for k,v in times.items()},
                              restarts=restarts,filters=filters)),flush=True)
        raise Done

    pairs.attempt = stop
    try:
        verify.solve(program.loop,method,timeout_ms=wall.remaining_ms())
    except Done:
        return
    raise ValueError("did not reach disjunctions")


def job(h,raw,methods,package):
    from .chc_stage import run,base
    cpu, = os.sched_getaffinity(0)
    batch = []
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp)/"input.smt2"
        path.write_bytes(raw)
        for method in methods:
            cmd = ["prlimit","--core=0",f"--as={base.LIMIT_AS}","--",sys.executable,
                   "-I","-B",Path(__file__),"--probe",package,path,method]
            stats,out,err,code = run.timed(cmd,tmp,10000)
            if code:
                raise ValueError((h,method,err.decode(errors="replace")[-1200:]))
            batch.append(dict(sha256=h,method=method,cpu=cpu,**stats,
                              details=json.loads(out) if code==0 else None))
    return batch


def describe(r,info):
    d = r["details"] or {}
    s = d.get("stats",{})
    z = s.get("partitions",{})
    c = s.get("contexts",{})
    re = d.get("restarts",[])
    filters = d.get("filters",[])
    return dict(sha256=r["sha256"],input=info["input"],method=r["method"],bits=d.get("bits"),
                ctx=c.get("stop"),rounds=c.get("rounds"),capture=s.get("first_conflict"),
                rebuild=s.get("rebuild",{}).get("stop"),expanded=s.get("expanded_rounds"),
                rows=s.get("rows_scanned"),stop=s.get("stop","timeout"),halt=z.get("halt"),
                restart_count=len(re),finished=sum(t[1]!="interrupted" for t in re),
                restart_rounds=sum(t[0] for t in re),probes=sum(t[2] for t in filters),
                partition_ms=z.get("elapsed_ms"),
                **{k+"_ms":d.get("times",{}).get(k) for k in ("path","filter","restart","fit")})


def study(root,workers):
    from .chc_deep_gap import ROOT,cohort,base,chc26,run
    from .chc_stage import layers,pinned
    from .chc_deep_gap_report import write_csv
    info,_,missing,_ = cohort()
    history = ROOT/"deep-gap/misses.csv"
    with history.open() as f:
        ids = sorted(r["sha256"] for r in csv.DictReader(f) if r["ctx"]=="unsafe abstraction")
    if len(ids)!=47 or len(set(ids))!=47 or not set(ids)<=missing:
        raise ValueError("unexpected context cohort")
    meta,raw = root/"probe_config.json",root/"probes.jsonl"
    source = json.loads((root/"config.json").read_text())["source"][METHODS[1]]
    cfg = dict(history=base.sha(history),source=source,timer=base.sha(Path(run.__file__)),
               driver=base.sha(Path(__file__)),methods=METHODS,limit_ms=10000,limit_as=base.LIMIT_AS)
    if workers:
        cpus = sorted(os.sched_getaffinity(0))[:workers]
        if not 0<len(cpus)==workers or raw.exists() or meta.exists():
            raise ValueError("need fresh probe directory and available cores")
        inputs = dict(chc26.load_dev())
        tasks = [(h,inputs[h],order(i)) for i,h in enumerate(ids)]
        with layers.snapshot("current") as pkg:
            if pinned.fingerprint(pkg)!=source:
                raise ValueError("solver differs from main run")
            meta.write_text(json.dumps(dict(cfg,cpus=cpus),indent=2)+"\n")
            with raw.open("x") as f:
                for batch in run.blocks(tasks,[[c] for c in cpus],job,pkg):
                    f.write(json.dumps(batch,separators=(",",":"))+"\n")
                    f.flush()
    record = json.loads(meta.read_text())
    cpus = record.pop("cpus")
    if cfg!=record:
        raise ValueError("different diagnostic protocol")
    rows = []
    batches = sorted((json.loads(line) for line in raw.read_text().splitlines()),key=lambda b:b[0]["sha256"])
    for i,(h,batch) in enumerate(zip(ids,batches,strict=True)):
        if ([r["method"] for r in batch]!=order(i) or batch[0]["cpu"] not in cpus
                or any(r["sha256"]!=h or r["cpu"]!=batch[0]["cpu"] or not 0<r["elapsed_ms"]<=10000
                       for r in batch)):
            raise ValueError("bad pair")
        for r in batch:
            rows.append(describe(r,info[h]))
    write_csv(root,"probe.csv",rows,bool(workers))
    for m in METHODS:
        group = [r for r in rows if r["method"]==m]
        print(m,len(group),Counter(r["ctx"] for r in group),Counter(r["halt"] for r in group))
        print("captured",sum(r["capture"] is not None for r in group),
              "completed",sum(r["finished"]>0 for r in group))
        print({k:round(sum(r[k] or 0 for r in group),2)
               for k in ("partition_ms","filter_ms","path_ms","restart_ms","fit_ms","expanded","rows","probes")})


if __name__=="__main__":
    if sys.argv[1:2]==["--probe"]:
        probe(Path(sys.argv[2]),Path(sys.argv[3]),sys.argv[4])
    else:
        parser = argparse.ArgumentParser(description=__doc__)
        parser.add_argument("folder",type=Path)
        parser.add_argument("--workers",type=int,default=0)
        args = parser.parse_args()
        study(args.folder,args.workers)
