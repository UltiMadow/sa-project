"""Audit and summarize archived dev-only proof diagnostics and break ablations."""
import argparse
from collections import Counter,defaultdict
import csv
import io
import json
from pathlib import Path
from statistics import median
import subprocess
import sys

from . import chc_deep_gap as study
from .chc_deep_gap import run,report,DEEP,ROOT

ENGINES = ("spacer","golem-spacer","golem-imc","golem-pdkind","golem-split-tpa","eldarica")
PORT = "golem-portfolio"
SHAPES = ("mixed","multi","integer")
BREAK_CERT = "(pc == 0) or (pc == 2 and x0 == x1 and x2 >= 0 and x2 <= 11 and (x0 < 0 or x2 <= x0)) or (pc == 1 and x0 == x2 and x1 >= 0 and x1 <= 11 and x3 <= 10 and x1+x3 >= 10 and (x1 == 11 or x1 == x0) and (x0 < 0 or x1 <= x0)) or (pc == 3 and x1 == x2)"


def check_break(h):
    # Check a human-derived explanation with the original frozen rules. The
    # solver never receives this formula, nor does this change benchmark data.
    code = ("import sys; sys.path.insert(0,sys.argv[1]); from loopinv.chc import parse_chc; "
            "p=parse_chc(sys.stdin.read()); p.check_invariant(sys.argv[2])")
    with study.pinned.package(commit=study.COMMIT,source_sha256=study.SOURCE) as pkg:
        subprocess.run([sys.executable,"-I","-B","-c",code,pkg.parent,BREAK_CERT],
                       input=dict(study.chc26.load_dev())[h],check=True)


def read(folder,missing,lost,focus):
    cfg = json.loads((folder/"config.json").read_text())
    if cfg!=study.config(cfg["cpus"],focus):
        raise ValueError("changed setup")
    schedule = study.schedule(missing,lost,focus)
    found = {}
    for line in (folder/"probes.jsonl").read_text().splitlines():
        batch = json.loads(line)
        i,cpu = batch[0]["index"],batch[0]["cpu"]
        if i in found or not 0<=i<len(schedule) or cpu not in cfg["cpus"]:
            raise ValueError("unexpected batch")
        _,h,modes = schedule[i]
        if tuple(r["mode"] for r in batch)!=modes:
            raise ValueError("bad order")
        for r in batch:
            limit = 23000 if r["mode"]=="long" else 10000
            if (r["index"]!=i or r["cpu"]!=cpu or r["sha256"]!=h or r["limit_ms"]!=limit
                    or not 0<r["elapsed_ms"]<=limit or r["status"] not in
                    ("EXHAUSTED","TIMEOUT","PROVED","UNKNOWN")):
                raise ValueError("invalid record")
            if r["status"]!="TIMEOUT" and event(r,"end").get("status")!=r["status"]:
                raise ValueError("missing terminal status")
            if r["status"]=="PROVED" and not event(r,"end").get("certificate"):
                raise ValueError("missing candidate")
        found[i] = batch
    if len(found)!=len(schedule):
        raise ValueError("incomplete diagnostic cohort")
    return [row for i in sorted(found) for row in found[i]]


def event(row,name):
    return next((e for e in row["events"] if e["event"]==name),{})


def classify(s,last,status):
    if status=="PROVED":
        return "proof"
    if not s:
        return "interrupted"
    if s["stop"]=="proved":
        return "final-check"
    why = s.get("refinement_stop","")
    if why=="round cap":
        return "rounds"
    if "time" in why or any(w in s["stop"] for w in ("time","canceled","cancelled")):
        return "time"
    if last in ("conflict","repair"):
        return last
    if "limit" in s["stop"] and "round" not in s["stop"]:
        return "limit"
    if why.startswith("repeated"):
        return "repeated"
    if s["stop"]=="no hypothesis or round limit":
        n = s["rounds"]-sum(s.get(k,{}).get("rounds",0) for k in ("focus","contexts"))
        if n>=384:
            return "rounds"
    return "other"


def describe(r,info):
    shape = info["shape"]
    tag = "location" if shape=="multi" else "pairs"
    part = event(r,tag)
    l = event(r,"location").get("stats",{})
    p = event(r,"pairs").get("stats",{})
    c = p.get("contexts",{})
    z = p.get("partitions",{})
    raw = event(r,"loaded")
    times = event(r,"cost").get("ms",{})
    ice = [e for e in r["events"] if e["event"]=="ice"]
    s = part.get("stats",{})
    last = part.get("last")
    cause = classify(s,last,r["status"])
    if shape=="multi":
        cost = {"local":times.get("local_total",0),"mask":times.get("mask_select",0),
                "edge":times.get("edge",0),"backward":times.get("backward",0),
                "summary":times.get("scc",0)}
    else:
        cost = {"guard":times.get("guard_select",0),"selection":times.get("pair_select",0),
                "SMT":times.get("pairs_smt",0),"context":times.get("context",0),
                "partition":times.get("partition",0)}
    item = dict(sha256=r["sha256"],input=info["input"],shape=shape,mode=r["mode"],trial=r["index"],
                cpu=r["cpu"],limit_ms=r["limit_ms"],elapsed_ms=r["elapsed_ms"],
                status=r["status"],cause=cause,stop=s.get("stop"),detail=s.get("refinement_stop"),
                last=last,largest_measured=max(cost,key=cost.get) if sum(cost.values()) else "",
                slots=raw.get("slots"),bits=raw.get("bits"),relations=raw.get("relations"),
                ice_rounds=sum(e["rounds"] for e in ice),ice_ms=round(sum(e["ms"] for e in ice),2),
                ice_reason=ice[-1]["reason"] if ice else "",mask_budget_ms=event(r,"budget").get("left_ms")
                if event(r,"budget").get("name_of_phase")=="mask" else None,
                summary=event(r,"scc").get("result"),joins=event(r,"scc").get("joins"))
    for prefix,values,keys in (
            ("loc",l,"stop refinement_stop cutpoints mask_rounds mask_samples local_rounds local_pairs "
                     "mask_columns edge_checks edge_hits backward_stop"),
            ("ctx",c,"stop regions rounds"),("rebuild",p.get("rebuild",{}),"stop rounds"),
            ("split",z,"restarts rejected halt"),("pair",p,"rounds expanded_rounds rows_scanned")):
        item.update({prefix+"_"+k:values.get(k) for k in keys.split()})
    for k in ("early","backward","scc","location","mask_select","local_total","edge","certificate",
              "pairs","guard_select","pair_select","pairs_smt","context","partition"):
        item[k+"_ms"] = times.get(k)
    tr = event(r,"trajectory")
    if tr:
        samples,choices = tr["samples"],tr["choices"]
        internal = sum(bool(x and y and x[0]==y[0]) for x,y in samples)
        item.update(first_local_after=choices[0][0] if choices else None,
                    self_edges=internal,trace_digest=tr["digest"],
                    first_bad=json.dumps(samples[0] if samples else None),
                    histories=" ".join(e["history"] for e in ice))
    return item


def comparison(info,data,missing):
    ours = report.solved(data[DEEP],report.P)
    proofs = {m:{h for h,r in info.items() if r[m]=="PROVED"} for m in (*ENGINES,PORT)}
    proofs["Golem-single-union"] = set.union(*(proofs[m] for m in ENGINES[1:5]))
    proofs["all-single-union"] = set.union(*(proofs[m] for m in ENGINES))
    for m,p in proofs.items():
        diff = p & missing
        if (p-ours)!=diff:
            raise ValueError("external result outside reference-safe subset")
        times = [float(info[h][m+"_elapsed_ms"]) for h in diff] if m in ENGINES+(PORT,) else []
        yield dict(method=m,proved=len(p),common=len(ours&p),only_deep=len(ours-p),
                   gap=len(diff),**{s:sum(info[h]["shape"]==s for h in diff) for s in SHAPES},
                   median_gap_ms=round(median(times),2) if times else None,
                   unique_single=sum(not any(info[h][j]=="PROVED" for j in ENGINES if j!=m)
                                     for h in diff) if m in ENGINES else None)


def write_csv(folder,name,rows,write):
    if not rows:
        raise ValueError("empty table")
    buf = io.StringIO()
    w = csv.DictWriter(buf,fieldnames=list(rows[0]),lineterminator="\n")
    w.writeheader()
    w.writerows(rows)
    path = folder/name
    if write:
        path.write_text(buf.getvalue())
    elif buf.getvalue()!=path.read_text():
        raise ValueError("inconsistent table "+name)

def cross(rows,info,missing):
    by = {(r["sha256"],r["mode"]):r for r in rows}
    for h in sorted(missing):
        a,b,c = (by[h,m] for m in study.NORMAL)
        ref = info[h]
        wins = [m for m in ENGINES if ref[m]=="PROVED"]
        yield dict(sha256=h,input=ref["input"],family=ref["family"],shape=ref["shape"],label=ref["label"],
                   external=len(wins),**{m:ref[m] for m in (*ENGINES,PORT)},
                   default=a["cause"],repeat=b["cause"],long=c["cause"],
                   same_stop=int(a["cause"]==b["cause"]),last=a["last"],ctx=a["ctx_stop"],
                   summary=a["summary"],rebuild=a["rebuild_stop"],split=a["split_halt"],
                   restarts=a["split_restarts"],largest=a["largest_measured"])


def summarize(folder,write=False,workers=0):
    info,data,missing,lost = study.cohort()
    raw = read(folder/"all",missing,lost,False)
    focus = read(folder/"break",missing,lost,True)
    if workers:
        check_break(lost)
        certs = {i:{r["sha256"]:dict(event(r,"end"),evidence="rule-model")}
                 for i,r in enumerate(raw+focus) if r["status"]=="PROVED"}
        report.replay(certs,workers)
    rows = [describe(r,info[r["sha256"]]) for r in raw]
    obs = [describe(r,info[lost]) for r in focus]
    summary = list(cross(rows,info,missing))
    write_csv(folder,"phases.csv",rows,write)
    write_csv(folder,"break.csv",obs,write)
    write_csv(folder,"misses.csv",summary,write)
    write_csv(folder,"baselines.csv",list(comparison(info,data,missing)),write)
    print("same terminal class:",sum(r["same_stop"] for r in summary))
    for shape in SHAPES:
        part = [r for r in summary if r["shape"]==shape]
        print(shape,len(part),sum(r["external"]>0 for r in part))
        for key in ("default","repeat","long","ctx","split"):
            print(key,dict(Counter(r[key] for r in part)))
    for mode in study.FOCUS:
        batch = [r for r in obs if r["mode"]==mode]
        print(mode,dict(Counter(r["cause"] for r in batch)),
              "median mask rounds",median(r["loc_mask_rounds"] for r in batch))


if __name__=="__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("folder",type=Path)
    p.add_argument("--write",action="store_true")
    p.add_argument("--workers",type=int,default=0)
    a = p.parse_args()
    summarize(a.folder,a.write,a.workers)
