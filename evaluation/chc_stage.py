"""Time fresh development solvers with the frozen 10 s / 1 GiB CHC worker."""

import argparse
from contextlib import ExitStack
import json
import os
from pathlib import Path
import platform
import sys
import tempfile

from . import chc_strong as run
from .chc_strong import base, chc26, layers, pinned, E5


def job(h, raw, order, limit, packages):
    cpu, = os.sched_getaffinity(0)
    rows = []
    with tempfile.TemporaryDirectory(prefix="chc-stage-") as tmp:
        path = Path(tmp)/"input.smt2"
        path.write_bytes(raw)
        for i,m in enumerate(order):
            cmd = ["prlimit","--core=0",f"--as={base.LIMIT_AS}","--",sys.executable,
                   "-I","-B",layers.__file__,"--worker",m,packages[m],path,str(limit)]
            stats,stdout,stderr,code = run.timed(cmd,tmp,limit)
            answer = run.parse(E5,stdout,stderr,code,tmp)
            if answer["status"] not in ("PROVED","VIOLATED","UNKNOWN","TIMEOUT"):
                raise ValueError((h,m,answer,stderr[-400:]))
            rows.append(dict(sha256=h,method=m,cpu=cpu,order=i,**stats,**answer))
    return rows


def evaluate(root, methods, workers, *, ids=None, limit=10_000, resume=False):
    import z3
    inputs = dict(chc26.load_dev())
    if len(inputs)!=805 or len(methods)!=len(set(methods)) or not methods:
        raise ValueError("unexpected cohort or methods")
    chosen = sorted(inputs if ids is None else ids)
    if not chosen or len(chosen)!=len(set(chosen)) or not set(chosen)<=inputs.keys():
        raise ValueError("expected unique development IDs")
    cpus = sorted(os.sched_getaffinity(0))[:workers]
    if not 1<=workers==len(cpus):
        raise ValueError("invalid CPU allocation")
    root.mkdir(parents=True,exist_ok=True)
    with ExitStack() as ctx:
        current = ctx.enter_context(layers.snapshot("current"))
        packages = dict.fromkeys(methods,current)
        if E5 in methods:
            packages[E5] = ctx.enter_context(pinned.package(commit=run.COMMIT,source_sha256=run.SOURCE))
        config = dict(methods=methods,source={k:pinned.fingerprint(v) for k,v in packages.items()},
                      runner=base.sha(Path(__file__)),worker=base.sha(Path(layers.__file__)),
                      timer=base.sha(Path(run.__file__)),dev=chc26.PARTITIONS["dev"],cpus=cpus,
                      limit_ms=limit,limit_as=base.LIMIT_AS,z3=z3.get_version_string(),
                      python=platform.python_version(),ids=chosen if ids is not None else "dev")
        cfg = root/"config.json"
        raw = root/"runs.jsonl"
        done = set()
        if cfg.exists():
            if not resume or json.loads(cfg.read_text())!=config:
                raise ValueError("choose an empty directory or resume identical settings")
            if raw.exists():
                for line in raw.read_text().splitlines():
                    rows = json.loads(line)
                    if {r["method"] for r in rows}!=set(methods):
                        raise ValueError("partial pair")
                    done.add(rows[0]["sha256"])
        else:
            if raw.exists():
                raise ValueError("unidentified data")
            cfg.write_text(json.dumps(config,indent=2)+"\n")
        tasks = [(h,inputs[h],methods[i%len(methods):]+methods[:i%len(methods)],limit)
                 for i,h in enumerate(chosen) if h not in done]
        with raw.open("a") as f:
            for i,rows in enumerate(run.blocks(tasks,[[c] for c in cpus],job,packages),len(done)+1):
                f.write(json.dumps(rows,separators=(",",":"))+"\n")
                f.flush()
                if i%100==0 or i==len(chosen):
                    print(root.name,i,len(chosen),flush=True)


if __name__=="__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("output",type=Path)
    p.add_argument("methods",nargs="+")
    p.add_argument("--workers",type=int,default=16)
    p.add_argument("--resume",action="store_true")
    args = p.parse_args()
    evaluate(args.output,args.methods,args.workers,resume=args.resume)
