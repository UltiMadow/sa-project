"""NetBSD follow-up. Cross both methods with the context timer on the same CPUs."""

import argparse
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
import gzip
import json
from multiprocessing import get_context
from pathlib import Path
from statistics import mean

from . import chc_local as run, chc_local_study as study, chc_local_report as report
from .chc_local import E3,E4,NETBSD,base,pinned
from .chc_relation_cert_report import replay_task

ARMS = ((E3,False),(E4,False),(E3,True),(E4,True))
FILES = ("design.json","observations.json.gz","summary.csv")


def schedule(cpus):
    # Four treatments per CPU. Stagger both the method and recording order.
    for t in (1,2):
        for shift in (0,1,3,2):
            yield [(c,t,*ARMS[(i+shift+2*(t-1))%4]) for i,c in enumerate(cpus)]


def one(job):
    cpu,t,m,timed,pkg,raw = job
    if timed:
        return study.one(("netbsd",NETBSD,cpu,t,m,raw,pkg))
    return run.job((cpu,t,m,NETBSD,raw,pkg))


def config(parent):
    cfg = json.loads((parent/"settings.json").read_text())
    return dict(study=study.config(cfg),script=base.sha(Path(__file__)),
                settings=base.sha(parent/"settings.json"),cpus=cfg["load"])


def collect(parent):
    out = parent/"cross"
    out.mkdir()
    cfg = json.loads((parent/"settings.json").read_text())
    cpus = cfg["load"]
    raw = dict(run.chc26.load_dev())[NETBSD]
    records = []
    (out/"design.json").write_text(json.dumps(config(parent),indent=2)+"\n")
    with (pinned.package(commit=run.COMMIT,source_sha256=run.SOURCE) as frozen,
          run.pairs.bench.snapshot(E4) as current,
          ProcessPoolExecutor(len(cpus),mp_context=get_context("spawn")) as pool):
        pkgs = {E3:frozen,E4:current}
        if run.config(pkgs,cfg["cpus"],cpus)!=cfg:
            raise ValueError("different solver builds")
        for i,wave in enumerate(schedule(cpus)):
            jobs = [(c,t,m,timed,pkgs[m],raw) for c,t,m,timed in wave]
            records.extend(pool.map(one,jobs))
            print("NetBSD crossover",i+1,flush=True)
    (out/"observations.json.gz").write_bytes(gzip.compress(json.dumps(records).encode(),mtime=0))


def validate(cpus,records):
    groups = {arm:[] for arm in ARMS}
    plan = (item for wave in schedule(cpus) for item in wave)
    for (c,t,m,timed),v in zip(plan,records,strict=True):
        if (int(v["cpu"])!=c or int(v["trial"])!=t or v["sha256"]!=NETBSD
                or v["status"] not in ("PROVED","TIMEOUT","UNKNOWN")
                or v.get("arm" if timed else "method")!=m
                or not 0<float(v["elapsed_ms"])<=base.LIMIT_MS
                or (v["status"]=="TIMEOUT" and float(v["elapsed_ms"])!=base.LIMIT_MS)
                or bool(v.get("certificate"))!=(v["status"]=="PROVED")):
            raise ValueError("invalid crossover observation")
        if timed:
            report.net.validate_context(dict(v,mode=m))
            if v["context"]["meta"]["caches"]!={"cache_atoms":True,"cache_certificate":True}:
                raise ValueError("missing context caches")
        elif "context" in v:
            raise ValueError("unexpected instrumentation")
        groups[m,timed].append(v)
    return groups


def table(groups):
    rows = []
    for (m,timed),group in groups.items():
        stops = Counter(report.net_row(v)["outcome"] for v in group if timed)
        means = {k:round(mean(float(r[k]) for r in group),3) for k in ("elapsed_ms","cpu_ms")}
        rows.append(dict(method=m,timed=int(timed),runs=len(group),
                         proved=sum(map(report.old.decision,group)),**means,stops=json.dumps(stops,sort_keys=True)))
    return report.old.csv_text(tuple(rows[0]),rows)


def manifest(folder):
    return "".join(f"{base.sha(folder/k)}  {k}\n" for k in FILES)


def audit(parent,*,write=False,replay=False):
    out = parent/"cross"
    if not write and (out/"SHA256SUMS").read_text()!=manifest(out):
        raise ValueError("changed crossover data")
    design = json.loads((out/"design.json").read_text())
    if design!=config(parent):
        raise ValueError("wrong crossover configuration")
    observations = json.loads(gzip.decompress((out/"observations.json.gz").read_bytes()))
    content = table(validate(design["cpus"],observations))
    if replay:
        decisions = [r for r in observations if report.old.decision(r)]
        if decisions:
            with pinned.package(commit=run.COMMIT,source_sha256=run.SOURCE) as pkg:
                result = replay_task((NETBSD,dict(run.chc26.load_dev())[NETBSD],decisions),package=pkg)
                if result[0]!=len(decisions):
                    raise ValueError("missing crossover proof")
        print("Replayed",len(decisions),"NetBSD proofs")
    if write:
        (out/"summary.csv").write_text(content)
        (out/"SHA256SUMS").write_text(manifest(out))
    elif content!=(out/"summary.csv").read_text():
        raise ValueError("different crossover summary")
    return content


if __name__=="__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--parent",type=Path,default=run.ARCHIVE)
    parser.add_argument("--collect",action="store_true")
    parser.add_argument("--replay",action="store_true")
    args = parser.parse_args()
    out = args.parent/"cross"
    if args.collect and not (out/"observations.json.gz").exists():
        collect(args.parent)
    print(audit(args.parent,write=args.collect,replay=args.replay or args.collect))
