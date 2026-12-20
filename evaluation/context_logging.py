"""Offline intervention on the projected guard regression, separate from scoring."""
import argparse
import csv
import json
import os
from pathlib import Path
import sys
import tempfile
from time import monotonic


def worker(package, path, record):
    sys.path.insert(0,str(package.parent))
    from loopinv import chc, contexts, disjunctions, verify
    from loopinv.ice import Budget
    if Path(verify.__file__).parent!=package:
        raise ValueError("wrong solver")
    start = monotonic()
    def log(event,**kw):
        print(json.dumps(dict(event=event,ms=round((monotonic()-start)*1000,2),**kw)),flush=True)
    wall = Budget(10000)
    p = chc.load_chc(path,budget=wall)
    original,guard = contexts.attempt,disjunctions.learn

    def observe(*args,**kwargs):
        if not record:
            kwargs.update(provenance=None,capture_final=False)
        try:
            return original(*args,**kwargs)
        finally:
            log("initial",stats=args[3])

    def learn(*args,**kwargs):
        log("guard",remaining=int(1000*(args[4].deadline-monotonic())))
        result = None
        try:
            result = guard(*args,**kwargs)
            return result
        finally:
            log("guard-stop",proof=bool(result),rounds=args[5]["rounds"])
    contexts.attempt,disjunctions.learn = observe,learn
    result = verify.solve(p.loop,"context-affine",timeout_ms=wall.remaining_ms())
    if result["status"]=="PROVED":
        p.check_invariant(result["invariant"],wall)
    if result["status"]=="VIOLATED":
        raise ValueError("unexpected result")
    log("end",status=result["status"],reason=result["reason"])


def pair(h,raw,rep,pkg):
    from .chc_next import stage
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp)/"case.smt2"
        path.write_bytes(raw)
        for record in (rep%2,1-rep%2):
            cmd = ["prlimit","--core=0",f"--as={stage.base.LIMIT_AS}","--",sys.executable,
                   "-I","-B",Path(__file__).resolve(),"--worker",pkg,path,str(record)]
            stats,out,err,code = stage.run.timed(cmd,tmp,10000)
            if code:
                raise ValueError(err[-400:])
            events = [json.loads(line) for line in out.splitlines()]
            by = {e["event"]:e for e in events}
            yield dict(sha256=h,repeat=rep,record=record,cpu=next(iter(os.sched_getaffinity(0))),
                       elapsed_ms=stats["elapsed_ms"],status="TIMEOUT" if code is None else by["end"]["status"],
                       context_stop=by["initial"]["stats"]["stop"],
                       context_ms=by["initial"]["stats"]["elapsed_ms"],
                       guard_ms=by["guard"]["remaining"],guard_proof=by["guard-stop"]["proof"],
                       rounds=by["guard-stop"]["rounds"])


def job(*args):
    return list(pair(*args))


def run(folder):
    from .context_trials import stage,report
    from .context_report import CANDIDATE,validate
    from .hull_release import cohort
    info,*_ = cohort()
    config, data = report.read(folder,info)
    validate(config,sorted(info),0)
    dev = dict(stage.chc26.load_dev())
    h, = [h for h in info if Path(info[h]["input"]).name=="cd_000.smt2"]
    cpus = [[c] for c in sorted(os.sched_getaffinity(0))[:4]]
    with stage.layers.snapshot("current") as pkg:
        if stage.pinned.fingerprint(pkg)!=CANDIDATE:
            raise ValueError("wrong candidate package")
        rows = [r for batch in stage.run.blocks([(h,dev[h],i) for i in range(4)],cpus,job,pkg)
                for r in batch]
    with (folder/"logging.csv").open("x") as f:
        writer = csv.DictWriter(f,fieldnames=list(rows[0]),lineterminator="\n")
        writer.writeheader()
        for r in sorted(rows,key=lambda r:r["repeat"]):
            writer.writerow(r)
            print(*list(r.values())[1:])


if __name__=="__main__":
    if sys.argv[1]=="--worker":
        worker(Path(sys.argv[2]),Path(sys.argv[3]),int(sys.argv[4]))
    else:
        parser = argparse.ArgumentParser(description=__doc__)
        parser.add_argument("folder",type=Path)
        run(parser.parse_args().folder)
