"""First-observation budget diagnosis on the twelve preselected development cases."""
import argparse
import json
import os
from pathlib import Path
import sys
import tempfile
from time import monotonic


def child(package,path,method):
    sys.path.insert(0,str(package.parent))
    from loopinv import verify,chc,ice,locations,disjunctions,contexts,scheduling
    if Path(verify.__file__).parent!=package:
        raise ValueError("different package")
    wall = ice.Budget(10000)
    program = chc.load_chc(path,budget=wall)

    def emit(event,**stats):
        print(json.dumps(dict(event=event,at_ms=round(1000*(monotonic()-wall.started),2),**stats)),flush=True)

    emit("load",bits=len(program.loop.bool_slots),slots=len(program.loop.state))
    def monitor(owner,name,tag):
        fn = getattr(owner,name)
        def observe(*a,**kw):
            t = monotonic()
            result = fn(*a,**kw)
            ms = round(1000*(monotonic()-t),3)
            if tag=="ice":
                emit(tag,ms=ms,reason=result.reason,rounds=result.rounds)
            elif tag=="probe":
                emit(tag,ms=ms,details=a[0].early_event)
            elif tag=="context":
                emit(tag,ms=ms,details=a[3])
            else:
                emit(tag,ms=ms,details=result[1])
            return result
        setattr(owner,name,observe)
    monitor(verify,"synthesize","ice")
    monitor(scheduling.Interleaver,"before_pool","probe")
    monitor(locations,"attempt","locations")
    monitor(disjunctions,"attempt","pairs")
    monitor(contexts,"attempt","context")
    result = verify.solve(program.loop,method,timeout_ms=wall.remaining_ms())
    emit("return",status=result["status"],reason=result["reason"])


def job(h,src,methods,packages):
    from .chc_stage import base,run
    cpu, = os.sched_getaffinity(0)
    rows = []
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp)/"in.smt2"
        path.write_bytes(src)
        for method in methods:
            cmd = ["prlimit","--core=0",f"--as={base.LIMIT_AS}","--",sys.executable,"-I","-B",
                   Path(__file__),"--worker",packages[method],path,method]
            stats,out,err,code = run.timed(cmd,tmp,10000)
            if code:
                raise ValueError((h,method,err[-1000:]))
            events = [json.loads(line) for line in out.split(b"\n")[:-1]]
            rows.append(dict(sha256=h,method=method,cpu=cpu,events=events,**stats))
    return rows


def summarize(item,info):
    events = item["events"]
    def stage(name):
        return next((e for e in events if e["event"]==name),{})
    def detail(name):
        return stage(name).get("details") or {}
    loc = detail("locations")
    ctx = detail("context")
    return dict(sha256=item["sha256"],input=info["input"],method=item["method"],cpu=item["cpu"],
                probe_ms=stage("probe").get("ms"),ice_end_ms=max((e["at_ms"] for e in events if e["event"]=="ice"),default=None),
                loc_ms=stage("locations").get("ms"),loc_stop=loc.get("stop"),mask_rounds=loc.get("mask_rounds"),
                ctx_ms=stage("context").get("ms"),ctx_stop=ctx.get("stop"),ctx_rounds=ctx.get("rounds"),
                ctx_bits=stage("load").get("bits"),slots=stage("load").get("slots"),
                pair_stop=detail("pairs").get("stop"),last=events[-1]["event"] if events else "none",
                elapsed_ms=item["elapsed_ms"])


def study(folder,candidate,workers):
    from .chc_next import BASE,COMMIT,SOURCE,select,cohort,stage
    from .chc_deep_gap_report import write_csv
    info,*_ = cohort()
    ids = select(info,"stress")
    methods = [BASE,candidate] if candidate else [BASE]
    raw,meta = folder/"events.jsonl",folder/"config.json"
    if workers:
        cpus = sorted(os.sched_getaffinity(0))[:workers]
        inputs = dict(stage.chc26.load_dev())
        folder.mkdir(exist_ok=True,parents=True)
        with stage.pinned.package(commit=COMMIT,source_sha256=SOURCE) as base,stage.layers.snapshot("current") as new:
            packages = {BASE:base}
            if candidate:
                packages[candidate] = new
            cfg = dict(source={m:stage.pinned.fingerprint(p) for m,p in packages.items()},cpus=cpus,
                       limit_ms=10000,driver=stage.base.sha(Path(__file__)))
            tasks = [(h,inputs[h],methods[::-1] if i%2 else methods) for i,h in enumerate(ids)]
            with raw.open("x") as f:
                meta.write_text(json.dumps(cfg,indent=2)+"\n")
                for batch in stage.run.blocks(tasks,[[c] for c in cpus],job,packages):
                    f.write(json.dumps(batch,separators=(",",":"))+"\n")
                    f.flush()
    cfg = json.loads(meta.read_text())
    if (cfg["source"].get(BASE)!=SOURCE or set(cfg["source"])!=set(methods)
            or cfg["driver"]!=stage.base.sha(Path(__file__))):
        raise ValueError("changed setup")
    batches = sorted((json.loads(s) for s in raw.read_text().splitlines()),key=lambda b:b[0]["sha256"])
    rows = []
    for i,(h,batch) in enumerate(zip(ids,batches,strict=True)):
        if ([r["method"] for r in batch]!=(methods[::-1] if i%2 else methods)
                or any(r["sha256"]!=h or r["cpu"]!=batch[0]["cpu"] or r["cpu"] not in cfg["cpus"] for r in batch)):
            raise ValueError("wrong input or CPU")
        for item in batch:
            rows.append(summarize(item,info[h]))
    write_csv(folder,"phases.csv",rows,bool(workers))


if __name__=="__main__":
    if sys.argv[1]=="--worker":
        child(Path(sys.argv[2]),Path(sys.argv[3]),sys.argv[4])
    else:
        p = argparse.ArgumentParser(description=__doc__)
        p.add_argument("folder",type=Path)
        p.add_argument("--candidate")
        p.add_argument("--workers",type=int,default=0)
        a = p.parse_args()
        study(a.folder,a.candidate,a.workers)
