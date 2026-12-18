"""Instrument frozen E1's location search on just HOLA/31, outside main results."""

import argparse
from concurrent.futures import ProcessPoolExecutor
from hashlib import sha256
import json
from multiprocessing import get_context
import os
from pathlib import Path
import sys
import tempfile
from time import monotonic

ARMS = ("trace","allowance")
REPEATS = 4
EXTENSION = .5


def ms(seconds):
    return round(1000*seconds,4)


def worker(arm,package,path,limit):
    # One isolated interpreter per run. Patches die with the worker.
    sys.path[:0] = [str(package.parent),str(Path(__file__).resolve().parent)]
    import chc_layers
    from loopinv import locations as loc, elastic, chc, local_or
    from loopinv.reserve import TAIL
    if arm not in ARMS or TAIL!=1.5:
        raise ValueError("different diagnostic policy")
    log = path.with_suffix(".jsonl")
    meta,steps,samples = {},[],[]
    mode = None
    start = 0.
    cap = None

    def emit(event,**fields):
        with log.open("a") as f:
            print(json.dumps(dict(event=event,**fields),separators=(",",":")),file=f)

    def timed(target,key,fn,*args,**kwargs):
        t = monotonic()
        try:
            return fn(*args,**kwargs)
        except Exception:
            target["interrupted"] = key
            raise
        finally:
            target[key] = ms(monotonic()-t)

    def instrument(cls,method,key):
        fn = getattr(cls,method)

        def call(*a,**kw):
            return timed(meta,key,fn,*a,**kw)
        setattr(cls,method,call)

    attempt = loc.attempt
    learn = loc.LocationMasks.learn
    select = loc.LocationMasks.select
    local = local_or.select_local
    refine = loc.LocationMasks.refine
    violation = loc.violation
    certificate = loc.Graph.certificate
    final = chc.Program.check_invariant
    record = elastic.ElasticRefinement.record

    def search(loop,masks,wall,**kwargs):
        nonlocal start,cap
        start = monotonic()
        cap = wall.deadline
        meta.update(relations=len(loop.relation_arities),wall_left=ms(cap-start))
        result,stats = attempt(loop,masks,wall,**kwargs)
        meta["exit_left"] = ms(cap-monotonic())
        # Capture after the location attempt even if later BMC hits 10 seconds.
        meta["path"] = sha256(repr(samples).encode()).hexdigest()
        emit("location",meta=meta,stats=stats,steps=steps)
        return result,stats

    def train(bank,budget,stats,**kwargs):
        nonlocal mode
        progress = kwargs["progress"]
        t = monotonic()
        meta.update(removed=progress.removed,limit=ms(budget.deadline-start),
                    ceiling=ms(progress.ceiling-start),train_start=ms(t-start))
        if arm=="allowance":
            # Test whether the existing cap binds, without granting time up
            # front, changing any guards, or extending the wall deadline.
            progress.ceiling += EXTENSION
        meta["adjusted"] = ms(progress.ceiling-start)
        mode = "train"
        try:
            result = timed(meta,"training",learn,bank,budget,stats,**kwargs)
            meta["closed"] = result is not None
            return result
        finally:
            mode = None
            meta.update(left=ms(budget.deadline-monotonic()),
                        unused=ms(progress.ceiling-budget.deadline))

    def choose(bank,budget):
        row = dict(left=ms(budget.deadline-monotonic()))
        steps.append(row)
        return timed(row,"select",select,bank,budget)

    def choose_local(bank,budget,stats):
        # The first switch calls both selectors within one round. Later rounds
        # bypass LocationMasks.select and enter the local learner directly.
        if len(steps)<stats["mask_rounds"]:
            steps.append(dict(left=ms(budget.deadline-monotonic())))
        if len(steps)!=stats["mask_rounds"] or "local" in steps[-1]:
            raise ValueError("unexpected local selection order")
        return timed(steps[-1],"local",local,bank,budget,stats)

    def teacher(*a,**kw):
        if mode=="train":
            return timed(steps[-1],"teacher",violation,*a,**kw)
        if mode=="cert":
            return timed(meta,"rule_check",violation,*a,**kw)
        return violation(*a,**kw)

    def admit(bank,source,target):
        samples.append((source,target))
        return timed(steps[-1],"update",refine,bank,source,target)

    def renew(progress,*args):
        before = progress.budget.deadline
        result = record(progress,*args)
        steps[-1].update(grant=ms(progress.budget.deadline-before),
                         after=ms(progress.budget.deadline-monotonic()))
        return result

    def certify(graph,inv,budget,**kw):
        nonlocal mode
        mode = "cert"
        meta["cert_left"] = ms(budget.deadline-monotonic())
        try:
            return timed(meta,"certificate",certificate,graph,inv,budget,**kw)
        finally:
            meta["cert_end"] = ms(budget.deadline-monotonic())
            mode = None

    def check(*args,**kw):
        data = {}
        try:
            return timed(data,"external",final,*args,**kw)
        finally:
            emit("original",**data)

    instrument(loc.Graph,"compress","compress")
    instrument(loc.Graph,"backward","backward")
    instrument(loc.LocationMasks,"__init__","setup")
    loc.attempt = search
    loc.LocationMasks.learn = train
    loc.LocationMasks.select = choose
    local_or.select_local = choose_local
    loc.LocationMasks.refine = admit
    loc.violation = teacher
    loc.Graph.certificate = certify
    elastic.ElasticRefinement.record = renew
    chc.Program.check_invariant = check
    from loopinv import verify
    return chc_layers.worker(verify.CACHED,package,path,limit)


def schedule(cpus):
    for trial in range(1,REPEATS+1):
        yield [(cpu,trial,ARMS if (i+trial)%2 else ARMS[::-1])
               for i,cpu in enumerate(cpus)]


def run_job(job):
    from .chc_regions import base,pairs,HOLA
    cpu,trial,arm,raw,pkg = job
    os.sched_setaffinity(0,{cpu})
    if os.sched_getaffinity(0)!={cpu}:
        raise ValueError("unexpected diagnostic affinity")
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp)/"input.smt2"
        path.write_bytes(raw)
        cmd = ["prlimit","--core=0",f"--as={base.LIMIT_AS}","--",sys.executable,"-I","-B",
               Path(__file__).resolve(),"--worker",arm,pkg,path,str(base.LIMIT_MS)]
        t = pairs.cpu_seconds()
        result = base.measure(cmd,"quadratic",tmp)
        used = ms(pairs.cpu_seconds()-t)
        result.pop("method")
        if result["status"] not in ("TIMEOUT","UNKNOWN","PROVED"):
            raise RuntimeError(result["reason"])
        events = {}
        for line in path.with_suffix(".jsonl").read_text().splitlines():
            e = json.loads(line)
            events[e.pop("event")] = e
        if "location" not in events:
            raise ValueError("missing location trace")
        return dict(sha256=HOLA,cpu=cpu,trial=trial,arm=arm,cpu_ms=used,**result,**events)


def config(cpus):
    from .chc_regions import COMMIT,SOURCE,HOLA,base
    return dict(input=HOLA,commit=COMMIT,source=SOURCE,cpus=cpus,arms=list(ARMS),repeats=REPEATS,
                script=base.sha(Path(__file__)),extension_ms=ms(EXTENSION),timeout_ms=base.LIMIT_MS,
                address_space=base.LIMIT_AS)


def run(root,resume=False):
    from . import chc_regions as study
    cfg = json.loads((root/"settings.json").read_text())
    cpus = cfg["cpus"]
    if (cfg["methods"][study.E1]["solver_sha256"]!=study.SOURCE or cfg["frozen"]!=study.COMMIT
            or cfg["hola"]!=study.HOLA or not cpus):
        raise ValueError("wrong development run")
    settings = root/"hola.json"
    data = root/"hola.jsonl"
    done = []
    if settings.exists():
        if not resume or json.loads(settings.read_text())!=config(cpus):
            raise ValueError("changed HOLA probe or previous logs")
        done = [json.loads(line) for line in data.read_text().splitlines()]
    elif data.exists():
        raise ValueError("missing HOLA settings")
    else:
        settings.write_text(json.dumps(config(cpus),indent=2)+"\n")
    plan = list(schedule(cpus))
    expected = [(cpu,t,m) for batch in plan for cpu,t,ms_ in batch for m in ms_]
    if (len(done)%(2*len(cpus)) or
            [(v["cpu"],v["trial"],v["arm"]) for v in done]!=expected[:len(done)]):
        raise ValueError("incomplete HOLA batch")
    raw = dict(study.chc26.load_dev())[study.HOLA]
    with (study.pinned.package(commit=study.COMMIT,source_sha256=study.SOURCE) as pkg,
          ProcessPoolExecutor(len(cpus),mp_context=get_context("spawn")) as pool,
          data.open("a") as f):
        for batch in plan[len(done)//(2*len(cpus)):]:
            waves = []
            for i in range(2):
                jobs = [(cpu,t,arms[i],raw,pkg) for cpu,t,arms in batch]
                waves.append(list(pool.map(run_job,jobs)))
            for pair in zip(*waves,strict=True):
                for v in pair:
                    print(json.dumps(v,separators=(",",":")),file=f)
            f.flush()
            print("HOLA/31 batch",batch[0][1],flush=True)


if __name__=="__main__":
    if sys.argv[1:2]==["--worker"]:
        _,_,arm,pkg,path,limit = sys.argv
        print(json.dumps(worker(arm,Path(pkg),Path(path),int(limit))))
    else:
        from . import chc_regions
        parser = argparse.ArgumentParser(description=__doc__)
        parser.add_argument("--output",type=Path,default=chc_regions.OUT)
        parser.add_argument("--resume",action="store_true")
        args = parser.parse_args()
        run(args.output,args.resume)
