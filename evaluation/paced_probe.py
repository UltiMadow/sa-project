"""Separate timing probe on development inputs. No instrumentation in the main run."""
import argparse
import json
import os
from pathlib import Path
import sys
import tempfile
from time import monotonic


def instrument(method, package, path):
    sys.path.insert(0,str(package.parent))
    from loopinv import (chc, contexts, context_repair, disjunctions, locations, ranked,
                         scheduling, verify)
    from loopinv.ice import Budget,SearchStopped

    if Path(verify.__file__).parent!=package:
        raise RuntimeError("wrong solver snapshot")
    wall = Budget(10000)

    def emit(**record):
        print(json.dumps(record,separators=(",",":")),flush=True)

    def mark(name,begin,rounds=None,stop="",**extra):
        end = monotonic()
        emit(name=name,ms=round(1000*(end-begin),3),left_ms=round(1000*(wall.deadline-begin),3),
             end_ms=round(1000*(wall.deadline-end),3),rounds=rounds,stop=stop,**extra)

    def observe(module,fn,name,index=None):
        original = getattr(module,fn)

        def watch(*args,**kwargs):
            if name=="bmc" and args[0].early_event is not None:
                return original(*args,**kwargs)
            start = monotonic()
            stats = args[index] if index is not None else {}
            initial = stats.get("rounds",0)
            result = None
            try:
                result = original(*args,**kwargs)
                return result
            finally:
                rounds = stats.get("rounds",0)-initial
                stop = stats.get("halt",stats.get("stop",""))
                extra = {}
                if name=="bmc":
                    event = args[0].early_event or {}
                    rounds,stop = event.get("queries"),event.get("reason")
                    extra = {k:event.get(k) for k in ("last_unsat","prefix_checkpoint_ms","prefix_slice_ms")}
                elif name=="location" and result:
                    r = result[1]
                    rounds = sum(r.get(k,0) for k in ("backward_rounds","mask_rounds","goal_rounds"))
                    stop = r.get("stop","")
                elif name=="live" and result:
                    rounds = result[0].rounds
                    stop = result[0].status
                elif name=="guard":
                    extra = dict(expanded=stats.get("expanded_rounds",0),
                                 handoff=stats.get("guard_yield"),guard_budget_ms=round(1000*(args[4].deadline-start),3))
                    stop = "proved" if result else "handoff" if extra["handoff"] else "miss"
                mark(name,start,rounds,stop,**extra)

        setattr(module,fn,watch)

    observe(verify,"_live_search","live")
    observe(scheduling.Interleaver,"before_pool","bmc")
    observe(locations,"attempt","location")
    observe(ranked,"attempt","ranked",4)
    observe(contexts,"attempt","contexts",3)
    observe(disjunctions,"learn","guard",5)
    observe(context_repair,"attempt","repair",4)
    try:
        program = chc.load_chc(path,budget=wall)
        mark("frontend",wall.started)
        answer = verify.solve(program.loop,method,timeout_ms=wall.remaining_ms())
        checked = monotonic()
        if answer["status"]=="PROVED":
            program.check_invariant(answer["invariant"],wall)
        elif answer["status"]=="VIOLATED":
            program.check_trace(answer["trace"],wall)
        wall.remaining_ms()
        mark("check",checked)
        emit(status=answer["status"],reason=answer["reason"])
    except SearchStopped as exc:
        emit(status="UNKNOWN",reason=str(exc))


def panel(info,old):
    from .steady_load import panel as diagnostic
    from .paced_trials import MAIN
    fixed,_ = diagnostic(info)
    # Only historical timings define the extra sample. The residual includes
    # startup, probes and verification, so it is not itself a BMC measurement.
    rows = old[MAIN]
    other = [h for h,r in rows.items() if h not in fixed and info[h]["shape"]=="mixed"
             and r["status"]=="PROVED" and r["phase"]=="ice"]
    def score(h):
        r = rows[h]
        return r["elapsed_ms"]-r["ice_ms"]-r["import_ms"]
    return sorted(fixed+sorted(other,key=lambda h:(-score(h),h))[:8])


def job(h,raw,order,packages):
    from .paced_trials import stage
    cpu, = os.sched_getaffinity(0)
    with tempfile.TemporaryDirectory(prefix="paced-profile-") as tmp:
        path = Path(tmp)/"input.smt2"
        path.write_bytes(raw)
        rows = []
        for m in order:
            cmd = ["prlimit","--core=0",f"--as={stage.base.LIMIT_AS}","--",sys.executable,
                   "-I","-B",Path(__file__).resolve(),"--worker",m,packages[m],path]
            stats,out,err,code = stage.run.timed(cmd,tmp,10000)
            if code not in (None,0):
                raise RuntimeError((h,m,err.decode()[-500:]))
            events = [json.loads(line) for line in out.splitlines(keepends=True) if line.endswith(b"\n")]
            result = events.pop() if events and "status" in events[-1] else {}
            if code is None:
                result = dict(status="TIMEOUT",reason="wall time limit")
            if not result:
                raise ValueError("missing probe outcome")
            rows.append(dict(sha256=h,method=m,cpu=cpu,events=events,**result,**stats))
        return rows


def run(folder,write):
    from .paced_trials import MAIN,NEW,rel,stage,previous_batch,require_slots,SLOTS,snapshots,report
    from .paced_report import SOURCES,validate
    info,*_ = rel.cohort()
    _,_,old = previous_batch(info)
    fixed = panel(info,old)
    cfg,data = report.read(folder,info)
    validate(cfg,sorted(info),0)
    ids = sorted(set(fixed) | rel.changed({m:data[m] for m in (MAIN,NEW)}))
    methods = [MAIN,NEW]
    raw = folder/"probe.jsonl"
    digest = stage.base.sha(Path(__file__))
    if write:
        require_slots()
        dev = dict(stage.chc26.load_dev())
        cpus = sorted(os.sched_getaffinity(0))[:SLOTS]
        if cpus!=cfg["cpus"] or set(dev)!=set(info):
            raise ValueError("probe host or partition mismatch")
        tasks = [(h,dev[h],methods[::1 if i%2==0 else -1]) for i,h in enumerate(ids)]
        with snapshots() as packages:
            if any(stage.pinned.fingerprint(packages[m])!=SOURCES[m] for m in methods):
                raise ValueError("changed probe packages")
            batches = list(stage.run.blocks(tasks,[[c] for c in cpus],job,packages))
        rows = sorted((r for batch in batches for r in batch),key=lambda r:r["sha256"])
        raw.write_text("".join(json.dumps(dict(r,driver=digest,source=SOURCES[r["method"]]))+"\n" for r in rows))
    rows = [json.loads(line) for line in raw.read_text().splitlines()]
    if len(fixed)!=28 or len(rows)!=2*len(ids):
        raise ValueError("incomplete probe")
    table = []
    for i,h in enumerate(ids):
        a,b = rows[2*i:2*i+2]
        if ([a["method"],b["method"]]!=methods[::1 if i%2==0 else -1]
                or a["cpu"]!=b["cpu"] or a["cpu"] not in cfg["cpus"]):
            raise ValueError("wrong probe order or CPU")
        verdicts = set()
        for row in (a,b):
            m = row["method"]
            if row["sha256"]!=h or row["driver"]!=digest or row["source"]!=SOURCES[m]:
                raise ValueError("wrong input or snapshot")
            if row["status"] in ("PROVED","VIOLATED"):
                verdicts.add(row["status"])
            if data[m][h]["status"] in (report.P,report.V):
                verdicts.add(data[m][h]["status"])
            for event in row["events"]:
                table.append(dict(sha256=h,input=info[h]["input"],fixed=int(h in fixed),
                                  method=m,status=row["status"],
                                  **{k:event.get(k,"") for k in ("name","ms","left_ms","end_ms","rounds","stop",
                                  "expanded","handoff","guard_budget_ms","last_unsat","prefix_checkpoint_ms","prefix_slice_ms")}))
        if len(verdicts)>1:
            raise ValueError("probe contradiction")
    rel.write_csv(folder,"probe.csv",table,write)
    print("Profiled",len(ids),"development inputs in",len(rows),"isolated runs")


if __name__=="__main__":
    if sys.argv[1:2]==["--worker"]:
        instrument(sys.argv[2],Path(sys.argv[3]),Path(sys.argv[4]))
    else:
        parser = argparse.ArgumentParser(description=__doc__)
        parser.add_argument("folder",type=Path)
        parser.add_argument("--measure",action="store_true")
        options = parser.parse_args()
        run(options.folder,options.measure)
