"""Follow-up for NetBSD: instrument both versions twice on each development CPU slot."""

import argparse
from concurrent.futures import ProcessPoolExecutor
import csv
import json
import os
from pathlib import Path
import sys
import tempfile


def worker(method, package, path, limit):
    sys.path[:0] = [str(package.parent),str(Path(__file__).resolve().parent)]
    from loopinv import verify, ranked, contexts, disjunctions
    import chc_layers
    stats = path.with_suffix(".jsonl")

    def emit(stage, **data):
        # Partial or killed workers never contribute a positive verdict.
        with stats.open("a") as stream:
            print(json.dumps(dict(stage=stage,**data)),file=stream)

    synth = verify.synthesize

    def ice(*args,**kwargs):
        result = synth(*args,**kwargs)
        emit("ice",rounds=result.rounds,samples=len(result.history),queries=sum(result.queries.values()))
        return result

    def watch(module, name):
        attempt = module.attempt

        def observe(*args,**kwargs):
            result = attempt(*args,**kwargs)
            state = result[1] if name=="pairs" else args[-1]
            emit(name,**{k:state[k] for k in ("rounds","regions","elapsed_ms","stop","grant_ms","refinement_stop")
                         if k in state})
            return result
        module.attempt = observe

    verify.synthesize = ice
    watch(ranked,"ranked")
    watch(contexts,"contexts")
    watch(disjunctions,"pairs")
    answer = chc_layers.worker(method,package,path,limit)
    print(json.dumps(answer))


def one(job):
    from . import chc_elastic as run
    from . import chc_baseline as base
    h,raw,cpu,methods,t,pkgs = job
    os.sched_setaffinity(0,{cpu})
    results = []
    for m in methods:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)/"input.smt2"
            path.write_bytes(raw)
            cmd = ["prlimit","--core=0",f"--as={base.LIMIT_AS}","--",sys.executable,"-I","-B",
                   Path(__file__).resolve(),"--worker",m,pkgs[m],path,str(base.LIMIT_MS)]
            start = run.cpu_seconds()
            r = base.measure(cmd,"quadratic",tmp)
            r.update(sha256=h,method=m,cpu=cpu,trial=t,cpu_ms=round(1000*(run.cpu_seconds()-start),3))
            stages = [json.loads(line) for line in path.with_suffix(".jsonl").read_text().splitlines()
                      if line.endswith("}")]
            ice = [s for s in stages if s["stage"]=="ice"]
            named = {s["stage"]:s for s in stages}
            ctx = named.get("contexts",{})
            r.update(early_rounds=sum(s["rounds"] for s in ice),early_samples=sum(s["samples"] for s in ice),
                     ranked_rounds=named.get("ranked",{}).get("rounds",""),context_rounds=ctx.get("rounds",""),
                     context_ms=ctx.get("elapsed_ms",""),regions=ctx.get("regions",""),
                     context_stop=ctx.get("refinement_stop",ctx.get("stop","")),
                     pair_stop=named.get("pairs",{}).get("stop",""))
            results.append(r)
    return results


def validate(root, cfg, target):
    with (root/"slots.csv").open() as f:
        rows = list(csv.DictReader(f))
    expected = [(str(t),str(cpu),m) for t in (1,2) for i,cpu in enumerate(cfg["cpus"])
                for m in (("relation-cert","elastic-refinement") if (i+t)%2 else ("elastic-refinement","relation-cert"))]
    if [(r["trial"],r["cpu"],r["method"]) for r in rows] != expected:
        raise ValueError("unbalanced diagnostic slots")
    for r in rows:
        if (r["sha256"]!=target or r["status"] not in ("PROVED","TIMEOUT","UNKNOWN")
                or not 0<float(r["elapsed_ms"])<=10000
                or (r["status"]=="TIMEOUT" and float(r["elapsed_ms"])!=10000)
                or bool(r["certificate"])!=(r["status"]=="PROVED")):
            raise ValueError("invalid diagnostic record")
    return rows


def probe(root, resume):
    from . import chc_elastic as run, pinned, chc26
    from .chc_relation_cert_report import replay_task
    cfg = json.loads((root/"settings.json").read_text())
    cpus = cfg["cpus"]
    prior, focus = run.history()
    h, = [k for k in focus if prior[k]["input"].endswith("/NetBSD_loop_int.c_000.smt2")]
    if resume and (root/"slots.csv").exists():
        validate(root,cfg,h)
        return
    raw = dict(chc26.load_dev())[h]
    results = []
    with (pinned.package(commit=run.A_COMMIT,source_sha256=run.A_SOURCE) as a,
          run.bench.snapshot(run.D) as d, ProcessPoolExecutor(len(cpus)) as pool):
        pkgs = {run.A:a,run.D:d}
        if run.config(pkgs,cpus) != cfg:
            raise ValueError("different snapshots")
        for t in (1,2):
            jobs = [(h,raw,cpu,run.METHODS if (i+t)%2 else run.METHODS[::-1],t,pkgs)
                    for i,cpu in enumerate(cpus)]
            for pair in pool.map(one,jobs):
                results.extend(pair)
        if any(r["status"] not in ("PROVED","UNKNOWN","TIMEOUT") for r in results):
            raise ValueError("unexpected diagnostic outcome")
        proofs = [r for r in results if r["status"]=="PROVED"]
        if proofs:
            replay_task((h,raw,proofs),package=a)
    cols = ("sha256","trial","cpu","method","status","elapsed_ms","cpu_ms","early_rounds","early_samples",
            "ranked_rounds","context_rounds","regions","context_ms","context_stop","pair_stop","certificate")
    with (root/"slots.csv").open("x",newline="") as stream:
        writer = csv.DictWriter(stream,cols,extrasaction="ignore",lineterminator="\n")
        writer.writeheader()
        writer.writerows(results)
    print("Separate slot diagnostics",len(results),"replayed proofs",len(proofs))


if __name__ == "__main__":
    if sys.argv[1:2] == ["--worker"]:
        worker(sys.argv[2],Path(sys.argv[3]),Path(sys.argv[4]),int(sys.argv[5]))
    else:
        from . import chc_elastic as run
        parser = argparse.ArgumentParser(description=__doc__)
        parser.add_argument("--output",type=Path,default=run.OUT)
        parser.add_argument("--resume",action="store_true")
        args = parser.parse_args()
        probe(args.output,args.resume)
