"""Side-by-side instrumented, proof-only profiles on the frozen 47 dev collisions."""
import argparse
from collections import Counter
import csv
import json
import os
from pathlib import Path
from .chc_context_probe import job,describe


def study(root,workers,methods):
    if len(set(methods))!=len(methods) or len(methods)<2:
        raise ValueError("expected different profiles")
    def order(i):
        j = i%len(methods)
        return methods[j:]+methods[:j]
    from .chc_deep_gap import ROOT,cohort,base,chc26,run
    from .chc_stage import layers,pinned
    from .chc_deep_gap_report import write_csv
    info,_,missing,_ = cohort()
    history = ROOT/"deep-gap/misses.csv"
    with history.open() as f:
        ids = sorted(r["sha256"] for r in csv.DictReader(f) if r["ctx"]=="unsafe abstraction")
    if len(ids)!=47 or len(set(ids))!=47 or not set(ids)<=missing:
        raise ValueError("unexpected context cohort")
    meta,raw = root/"probe_config.json",root/"probes.jsonl"
    if workers:
        root.mkdir(exist_ok=True,parents=True)
    source = pinned.fingerprint(run.ROOT/"loopinv") if workers else json.loads(meta.read_text())["source"]
    if (root/"config.json").exists() and json.loads((root/"config.json").read_text())["source"][methods[-1]]!=source:
        raise ValueError("different paired release")
    cfg = dict(history=base.sha(history),source=source,timer=base.sha(Path(run.__file__)),
               worker=base.sha(Path(__file__).with_name('chc_context_probe.py')),
               driver=base.sha(Path(__file__)),methods=methods,limit_ms=10000,limit_as=base.LIMIT_AS)
    if workers:
        cpus = sorted(os.sched_getaffinity(0))[:workers]
        if not 0<len(cpus)==workers or raw.exists() or meta.exists():
            raise ValueError("need fresh probe directory and available cores")
        inputs = dict(chc26.load_dev())
        tasks = [(h,inputs[h],order(i)) for i,h in enumerate(ids)]
        with layers.snapshot("current") as pkg:
            if pinned.fingerprint(pkg)!=source:
                raise ValueError("solver differs from main run")
            meta.write_text(json.dumps(dict(cfg,cpus=cpus),indent=2)+"\n")
            with raw.open("x") as f:
                for batch in run.blocks(tasks,[[c] for c in cpus],job,pkg):
                    f.write(json.dumps(batch,separators=(",",":"))+"\n")
                    f.flush()
    record = json.loads(meta.read_text())
    cpus = record.pop("cpus")
    if cfg!=record:
        raise ValueError("different diagnostic protocol")
    rows = []
    batches = sorted((json.loads(line) for line in raw.read_text().splitlines()),key=lambda b:b[0]["sha256"])
    for i,(h,batch) in enumerate(zip(ids,batches,strict=True)):
        if ([r["method"] for r in batch]!=order(i) or batch[0]["cpu"] not in cpus
                or any(r["sha256"]!=h or r["cpu"]!=batch[0]["cpu"] or not 0<r["elapsed_ms"]<=10000
                       for r in batch)):
            raise ValueError("bad pair")
        for r in batch:
            row = describe(r,info[h])
            parts = (r["details"] or {}).get("stats",{}).get("partitions",{})
            for k in ("extensions","reused_points","skipped_depths","rejected","batch_added"):
                row[k] = parts.get(k)
            rows.append(row)
    write_csv(root,"probe.csv",rows,bool(workers))
    for m in methods:
        group = [r for r in rows if r["method"]==m]
        print(m,len(group),Counter(r["ctx"] for r in group),Counter(r["halt"] for r in group))
        print("captured",sum(r["capture"] is not None for r in group),
              "completed",sum(r["finished"]>0 for r in group))
        print({k:round(sum(r[k] or 0 for r in group),2)
               for k in ("partition_ms","filter_ms","path_ms","restart_ms","fit_ms","probes","extensions",
                         "reused_points","skipped_depths","rejected","batch_added","finished")})



if __name__=="__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("root",type=Path)
    p.add_argument("methods",nargs="+")
    p.add_argument("--workers",type=int,default=0)
    a = p.parse_args()
    study(a.root,a.workers,a.methods)
