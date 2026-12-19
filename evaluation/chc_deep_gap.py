"""Diagnose the proof misses of frozen deep-chc, strictly on the development partition."""
import argparse
import csv
import json
import os
from pathlib import Path
import sys
import tempfile

from . import chc_stage_report as report
from .chc_stage import run,base,pinned,chc26

COMMIT = "6ef6362295c8bcb03aa484b49520e3cbd2c2c4e8"
SOURCE = "4e92b4a7c130d62015200c92c53b3536e473285285e920e28afa3a8fa9bfaf29"
DEEP = "deep-chc"
ROOT = run.ROOT/"benchmarks/chc26"
CHILD = Path(__file__).with_name("chc_residual_worker.py")
NORMAL = ("default","repeat","long")
FOCUS = ("E5","deep","no-scc","legacy-ice","legacy-no-scc","long")
TRIALS = 6


def cohort():
    info,_,_ = report.cohort()
    for sub,names in (("deep",("runs.jsonl","config.json","comparison.csv")),("strong",("comparison.csv",))):
        folder = ROOT/sub
        sums = dict(line.split()[::-1] for line in (folder/"SHA256SUMS").read_text().splitlines())
        if any(base.sha(folder/name)!=sums[name] for name in names):
            raise ValueError("changed archive")
    cfg,data = report.read(ROOT/"deep",info)
    if cfg["source"][DEEP]!=SOURCE or cfg["ids"]!="dev" or cfg["limit_ms"]!=10000:
        raise ValueError("wrong deep-chc run")
    with (ROOT/"strong/comparison.csv").open() as f:
        rows = list(csv.DictReader(f))
    strong = {r["sha256"]:r for r in rows}
    if len(rows)!=805 or strong.keys()!=info.keys() or any(
            info[h][k]!=row[k] for h,row in strong.items() for k in ("input","label","shape")):
        raise ValueError("unaligned development records")
    safe = {h for h,r in info.items() if r["label"] in ("sat","sat_validated")}
    missing = safe-report.solved(data[DEEP],report.P)
    lost = missing & report.solved(data[run.E5],report.P)
    if (len(safe),len(missing),len(lost))!=(528,101,1):
        raise ValueError("unexpected cohort")
    return strong,data,missing,next(iter(lost))


def schedule(missing,lost,focus):
    keys = [lost]*TRIALS if focus else sorted(missing)
    modes = FOCUS if focus else NORMAL
    return [(i,h,modes[i%len(modes):]+modes[:i%len(modes)]) for i,h in enumerate(keys)]


def job(index,h,modes,raw,focus,packages):
    cpu, = os.sched_getaffinity(0)
    rows = []
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp)/"input.smt2"
        path.write_bytes(raw)
        for mode in modes:
            limit = 23000 if mode=="long" else 10000
            cmd = ["prlimit","--core=0",f"--as={base.LIMIT_AS}","--",sys.executable,"-I","-B",CHILD,
                   packages[mode=="E5"],path,str(limit),mode,"detail" if focus else "summary"]
            stats,out,err,code = run.timed(cmd,tmp,limit)
            if code:
                raise ValueError((h,mode,err.decode(errors="replace")[-1500:]))
            events = [json.loads(x) for x in out.split(b"\n")[:-1] if x]
            status = events[-1]["status"] if code is not None else "TIMEOUT"
            rows.append(dict(sha256=h,index=index,mode=mode,cpu=cpu,limit_ms=limit,
                             status=status,events=events,**stats))
    print(index,h[:7],"/".join(x["status"][:1] for x in rows),flush=True)
    return rows


def config(cpus,focus):
    return dict(dev=chc26.PARTITIONS["dev"],source=SOURCE,baseline=run.SOURCE,commit=COMMIT,
                focus=focus,cpus=cpus,limit_as=base.LIMIT_AS,runner=base.sha(Path(__file__)),
                worker=base.sha(CHILD),timer=base.sha(Path(run.__file__)),
                main_sha256=base.sha(ROOT/"deep/runs.jsonl"),external_sha256=base.sha(ROOT/"strong/comparison.csv"))


def evaluate(folder,focus,workers):
    _,_,missing,lost = cohort()
    inputs = dict(chc26.load_dev())
    cpus = sorted(os.sched_getaffinity(0))[:workers]
    if not 0<len(cpus)==workers:
        raise ValueError("invalid CPU list")
    folder.mkdir(parents=True,exist_ok=True)
    meta = folder/"config.json"
    path = folder/"probes.jsonl"
    cfg = config(cpus,focus)
    if meta.exists():
        if json.loads(meta.read_text())!=cfg:
            raise ValueError("different diagnostic configuration")
    elif not path.exists():
        meta.write_text(json.dumps(cfg,indent=2)+"\n")
    else:
        raise ValueError("unidentified results")
    done = {json.loads(line)[0]["index"] for line in path.read_text().splitlines()} if path.exists() else set()
    tasks = [(i,h,modes,inputs[h],focus) for i,h,modes in schedule(missing,lost,focus) if i not in done]
    with pinned.package(commit=COMMIT,source_sha256=SOURCE) as deep, \
            pinned.package(commit=run.COMMIT,source_sha256=run.SOURCE) as e5, path.open("a") as out:
        for batch in run.blocks(tasks,[[c] for c in cpus],job,(deep,e5)):
            out.write(json.dumps(batch,separators=(",",":"))+"\n")
            out.flush()


if __name__=="__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("folder",type=Path)
    p.add_argument("--focus",action="store_true")
    p.add_argument("--workers",type=int,default=12)
    args = p.parse_args()
    evaluate(args.folder,args.focus,args.workers)
