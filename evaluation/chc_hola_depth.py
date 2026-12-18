"""Exploratory follow-up: cap only Graph.backward in isolated E1 workers."""

from concurrent.futures import ProcessPoolExecutor
from multiprocessing import get_context
from pathlib import Path
import argparse
import json
import os
import sys
import tempfile

CAP = 2
ARMS = ("trace","short")


def worker(arm,pkg,path,limit):
    sys.path[:0] = [str(pkg.parent),str(Path(__file__).resolve().parent)]
    import chc_hola31
    from loopinv import locations
    if arm not in ARMS or locations.MAX_PROPAGATIONS!=8:
        raise ValueError("wrong backward policy")
    if arm=="short":
        locations.MAX_PROPAGATIONS = CAP
    # Both arms keep the standard location ceiling and use identical probes.
    return chc_hola31.worker("trace",pkg,path,limit)


def one(job):
    from .chc_regions import HOLA,base,pairs
    cpu,t,arm,raw,pkg = job
    os.sched_setaffinity(0,{cpu})
    if os.sched_getaffinity(0)!={cpu}:
        raise ValueError("wrong CPU")
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp)/"input.smt2"
        path.write_bytes(raw)
        cmd = ["prlimit","--core=0",f"--as={base.LIMIT_AS}","--",sys.executable,"-I","-B",
               Path(__file__).resolve(),"--worker",arm,pkg,path,str(base.LIMIT_MS)]
        start = pairs.cpu_seconds()
        result = base.measure(cmd,"quadratic",tmp)
        used = round(1000*(pairs.cpu_seconds()-start),4)
        result.pop("method")
        if result["status"] not in ("TIMEOUT","PROVED","UNKNOWN"):
            raise RuntimeError(result["reason"])
        for line in path.with_suffix(".jsonl").read_text().splitlines():
            event = json.loads(line)
            result[event.pop("event")] = event
        if "location" not in result:
            raise ValueError("missing trace")
        return dict(sha256=HOLA,trial=t,cpu=cpu,arm=arm,cpu_ms=used,**result)


def config(cpus):
    from . import chc_hola31 as probe
    from .chc_regions import base
    return dict(probe.config(cpus),arms=list(ARMS),extension_ms=0,cap=CAP,
                wrapper=base.sha(Path(__file__)))


def schedule(cpus):
    from . import chc_hola31 as probe
    for group in probe.schedule(cpus):
        yield [(cpu,t,ARMS if ms==probe.ARMS else ARMS[::-1]) for cpu,t,ms in group]


def run(root,resume):
    from . import chc_regions as study
    cfg = json.loads((root/"settings.json").read_text())
    cpus = cfg["cpus"]
    info = root/"depth.json"
    data = root/"depth.jsonl"
    if cfg["frozen"]!=study.COMMIT or cfg["hola"]!=study.HOLA:
        raise ValueError("wrong E1 cohort")
    if resume and info.exists() and json.loads(info.read_text())==config(cpus):
        return
    if data.exists() or info.exists():
        raise FileExistsError("use a new directory")
    raw = dict(study.chc26.load_dev())[study.HOLA]
    results = []
    with (study.pinned.package(commit=study.COMMIT,source_sha256=study.SOURCE) as pkg,
          ProcessPoolExecutor(len(cpus),mp_context=get_context("spawn")) as pool):
        for batch in schedule(cpus):
            waves = []
            for i in range(2):
                jobs = [(c,t,ms[i],raw,pkg) for c,t,ms in batch]
                waves.append(list(pool.map(one,jobs)))
            results.extend(v for pair in zip(*waves,strict=True) for v in pair)
            print("HOLA/31 backward cap batch",batch[0][1],flush=True)
    with data.open("x") as f:
        for v in results:
            print(json.dumps(v,separators=(",",":")),file=f)
    info.write_text(json.dumps(config(cpus),indent=2)+"\n")


if __name__=="__main__":
    if sys.argv[1:2]==["--worker"]:
        _,_,arm,pkg,path,limit = sys.argv
        print(json.dumps(worker(arm,Path(pkg),Path(path),int(limit))))
    else:
        from . import chc_regions as study
        p = argparse.ArgumentParser(description=__doc__)
        p.add_argument("--output",type=Path,default=study.OUT)
        p.add_argument("--resume",action="store_true")
        args = p.parse_args()
        run(args.output,args.resume)
