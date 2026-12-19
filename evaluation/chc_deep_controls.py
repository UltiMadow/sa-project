"""Synthetic-Deep-Reachability. Keep the paired JSON regression apart from CHC results."""
import argparse
import csv
import io
import json
import os
from pathlib import Path
import sys
import tempfile


def worker(method,package,path):
    sys.path.insert(0,str(Path(package).parent))
    from loopinv import verify
    from loopinv.model import parse_loop
    from loopinv.trace import check_trace
    from loopinv.challenge import verify_proof
    if Path(verify.__file__).parent!=Path(package):
        raise ValueError("unexpected solver")
    loop = parse_loop(json.loads(Path(path).read_text()))
    row = verify.solve(loop,method,timeout_ms=10_000)
    if row["status"]=="VIOLATED":
        check_trace(loop,row["trace"])
    if row["status"]=="PROVED":
        verify_proof(loop,row["invariant"])
    print(json.dumps({k:row.get(k) for k in ("status","phase","depth","reason","invariant","trace",
                                               "last_unsat","resumed_unsat","plain_queries")}))


if __name__=="__main__" and sys.argv[1:2]==["--worker"]:
    worker(*sys.argv[2:])
    sys.exit()


from . import chc_stage as stage
from .chc_deep_curve import METHODS
from .deep import ROOT


def job(case,order,packages):
    cpu, = os.sched_getaffinity(0)
    rows = []
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp)/"loop.json"
        path.write_text(json.dumps(case["spec"]))
        for m in order:
            cmd = ["prlimit","--core=0",f"--as={stage.base.LIMIT_AS}","--",sys.executable,
                   "-I","-B",Path(__file__).resolve(),"--worker",m,packages[m],path]
            cost,out,err,code = stage.run.timed(cmd,tmp,10_000)
            if code:
                raise ValueError((case["name"],m,err[-500:]))
            row = dict(status="TIMEOUT") if code is None else json.loads(out)
            rows.append(dict(name=case["name"],cpu=cpu,method=m,**row,**cost))
    return rows


def validate(case,ref,row):
    from loopinv.challenge import verify_proof
    from loopinv.model import parse_loop
    from loopinv.trace import check_trace
    if row["name"]!=case["name"] or not 0<row["elapsed_ms"]<=10000:
        raise ValueError("wrong input or duration")
    if row["status"] in ("TIMEOUT","UNKNOWN"):
        return
    loop = parse_loop(case["spec"])
    if row["status"]=="PROVED" and "invariant" in ref:
        verify_proof(loop,row["invariant"])
    elif row["status"]=="VIOLATED" and "depth" in ref:
        check_trace(loop,row["trace"])
        if not row["depth"]==row["trace"]["depth"]==ref["depth"]:
            raise ValueError("incorrect synthetic depth")
    else:
        raise ValueError("incorrect synthetic verdict")


def report(folder,run=False,workers=8):
    cfg = json.loads((folder/"config.json").read_text())
    if cfg["methods"]!=METHODS or cfg["limit_ms"]!=10000:
        raise ValueError("expected paired CHC settings")
    for name,digest in json.loads((ROOT/"manifest.json").read_text())["sha256"].items():
        if stage.base.sha(ROOT/name)!=digest:
            raise ValueError("changed synthetic data")
    cases = json.loads((ROOT/"dev.json").read_text())
    refs = json.loads((ROOT/"references.json").read_text())
    if len(cases)!=48 or {x["name"] for x in cases}!=refs.keys():
        raise ValueError("wrong suite")
    raw = folder/"controls.jsonl"
    tasks = [(case,METHODS[::(-1 if i%2 else 1)]) for i,case in enumerate(cases)]
    if run:
        cpus = sorted(os.sched_getaffinity(0))[:workers]
        if len(cpus)!=workers or workers<1:
            raise ValueError("invalid CPU allocation")
        with stage.layers.snapshot("current") as new, stage.pinned.package(
                commit=stage.run.COMMIT,source_sha256=stage.run.SOURCE) as base:
            packages = dict(zip(METHODS,(base,new)))
            if any(stage.pinned.fingerprint(pkg)!=cfg["source"][m] for m,pkg in packages.items()):
                raise ValueError("different solver version")
            batches = list(stage.run.blocks(tasks,[[c] for c in cpus],job,packages))
            raw.write_text("".join(json.dumps(b,separators=(",",":"))+"\n" for b in batches))
    batches = [json.loads(line) for line in raw.read_text().splitlines()]
    by_name = {rows[0]["name"]:rows for rows in batches}
    if by_name.keys()!=refs.keys() or len(batches)!=len(cases):
        raise ValueError("incomplete synthetic run")
    f = io.StringIO()
    w = csv.writer(f,lineterminator="\n")
    fields = ("method","cpu","status","elapsed_ms","phase","depth","resumed_unsat","plain_queries")
    w.writerow(["case","expected",*fields])
    for case,order in tasks:
        name = case["name"]
        rows = by_name[name]
        if [r["method"] for r in rows]!=order or rows[0]["cpu"]!=rows[1]["cpu"]:
            raise ValueError("bad pairing")
        for row in rows:
            validate(case,refs[name],row)
            expected = "PROVED" if "invariant" in refs[name] else "VIOLATED"
            w.writerow([name,expected,*(row.get(k) for k in fields)])
    path = folder/"controls.csv"
    if run:
        path.write_text(f.getvalue())
    elif path.read_text()!=f.getvalue():
        raise ValueError("changed results")
    print("Verified 48 paired synthetic development controls")


if __name__=="__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder",type=Path)
    parser.add_argument("--run",action="store_true")
    parser.add_argument("--workers",type=int,default=8)
    args = parser.parse_args()
    report(args.folder,args.run,args.workers)
