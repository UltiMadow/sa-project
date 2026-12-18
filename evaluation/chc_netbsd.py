"""Frozen D timing study on a single SHA-pinned NetBSD development input."""

import argparse
from concurrent.futures import ProcessPoolExecutor
import json
import os
from pathlib import Path
import sys
import tempfile

from . import chc26, chc_baseline as base, chc_elastic as elastic, chc_layers, pinned

COMMIT = "9cba7183be68f5e5db36c54955bbc03a8d36d2b1"
SOURCE = "09f900e730d067cc846b9be74e51b2e3b060cb4e52cdae54e7ad7eeaa072171c"
TARGET = "297dc4b9b2656959afdcb9a84834cedac344c2375d60a35088a40e90a105224a"
NAME = "vmt-chc-benchmarks/ctigar/NetBSD_loop_int.c_000.smt2"
OUT = chc_layers.ROOT/"build/chc26/netbsd"
ARCHIVE = chc_layers.ROOT/"benchmarks/chc26/netbsd"
WORKER = Path(__file__).with_name("chc_netbsd_probe.py")


def target():
    prior,focus = elastic.history()
    if TARGET not in focus or prior[TARGET]["input"] != NAME:
        raise ValueError("wrong diagnostic input")
    return dict(chc26.load_dev())[TARGET]


def one(job):
    cpu, mode, trial, package, raw = job
    os.sched_setaffinity(0,{cpu})
    if os.sched_getaffinity(0) != {cpu}:
        raise ValueError("failed to pin worker")
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp)/"input.smt2"
        path.write_bytes(raw)
        worker = [Path(chc_layers.__file__),"--worker",elastic.D] if mode=="plain" else [WORKER,mode]
        cmd = ["prlimit","--core=0",f"--as={base.LIMIT_AS}","--",sys.executable,"-I","-B",
               *worker,package,path,str(base.LIMIT_MS)]
        start = elastic.cpu_seconds()
        answer = base.measure(cmd,"quadratic",tmp)
        answer.pop("method")
        used = round((elastic.cpu_seconds()-start)*1000,3)
        if answer["status"] not in ("TIMEOUT","UNKNOWN","PROVED"):
            raise ValueError(answer["reason"])
        events = {}
        if mode != "plain":
            for line in path.with_suffix(".jsonl").read_text().splitlines():
                event = json.loads(line)
                events[event.pop("stage")] = event
            if "context" not in events:
                raise ValueError("missing stage log")
    return dict(sha256=TARGET,mode=mode,trial=trial,cpu=cpu,cpu_ms=used,**answer,**events)

MODES = ("plain","trace","certificate","memo")
REPEATS = 4


def schedule(cpus):
    # Each block gives each CPU every treatment exactly once. Orders reverse
    # between blocks to distribute both warm-up and system load.
    for block in range(REPEATS):
        direction = 1 if block%2 == 0 else -1
        for turn in range(len(MODES)):
            trial = block*len(MODES)+turn+1
            yield [(cpu,MODES[(index+direction*turn+block)%len(MODES)],trial)
                   for index,cpu in enumerate(cpus)]


def config(cpus):
    import z3
    return dict(commit=COMMIT,source=SOURCE,strategy=elastic.D,sha256=TARGET,input=NAME,
                cpus=cpus,repeats=REPEATS,modes=list(MODES),limit_ms=base.LIMIT_MS,
                address_space=base.LIMIT_AS,dev_sha256=chc26.PARTITIONS["dev"],
                python=sys.version.split()[0],z3=z3.get_version_string(),
                runner=base.sha(Path(__file__)),probe=base.sha(WORKER),
                worker=base.sha(Path(chc_layers.__file__)),timer=base.sha(Path(base.__file__)))


def run(folder, workers):
    if workers < 4 or workers%4:
        raise ValueError("give an equal number of slots to each arm")
    cpus = elastic.affinity(os.sched_getaffinity(0),workers)
    raw = target()
    cfg = config(cpus)
    folder.mkdir(parents=True,exist_ok=True)
    with (pinned.package(commit=COMMIT,source_sha256=SOURCE) as pkg,
          ProcessPoolExecutor(workers) as pool, (folder/"raw.jsonl").open("x") as stream):
        (folder/"settings.json").write_text(json.dumps(cfg,indent=2)+"\n")
        for batch in schedule(cpus):
            jobs = [(*spec,pkg,raw) for spec in batch]
            for row in pool.map(one,jobs):
                print(json.dumps(row,separators=(",",":")),file=stream,flush=True)
            print("Batch",batch[0][-1],flush=True)


if __name__=="__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=OUT)
    parser.add_argument("--workers", type=int, default=8)
    args = parser.parse_args()
    run(args.output,args.workers)
