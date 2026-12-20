"""Audit CHC development runs and optionally replay evidence with frozen E5."""

import argparse
from collections import defaultdict
from concurrent.futures import ProcessPoolExecutor
import csv
from functools import partial
import io
import json
from multiprocessing import get_context
from pathlib import Path
from statistics import mean, median

from . import chc_stage as stage, chc_strong as run
from .chc_relation_cert_report import replay_task
from .chc_strong_diagnosis import cohort

P,V = "PROVED","VIOLATED"
RAW = ("config.json","runs.jsonl")


def read(folder,info):
    cfg = json.loads((folder/"config.json").read_text())
    methods = cfg["methods"]
    if (cfg["dev"] != run.chc26.PARTITIONS["dev"] or cfg["limit_as"] != run.base.LIMIT_AS
            or cfg["timer"]!=run.base.sha(Path(run.__file__))
            or cfg["runner"]!=run.base.sha(Path(stage.__file__))
            or cfg["worker"]!=run.base.sha(Path(run.layers.__file__))
            or set(cfg["source"])!=set(methods) or len(set(methods))!=len(methods)):
        raise ValueError("different protocol")
    if run.E5 in methods and cfg["source"][run.E5]!=run.SOURCE:
        raise ValueError("wrong E5 baseline")
    selected = sorted(info if cfg["ids"]=="dev" else cfg["ids"])
    if not set(selected)<=info.keys() or len(selected)!=len(set(selected)):
        raise ValueError("wrong development inputs")
    return read_rows(folder, info, cfg, selected)


def read_rows(folder, info, cfg, selected):
    """Check observations after the caller has authenticated a cohort and protocol."""
    methods = cfg["methods"]
    positions = {h:i%len(methods) for i,h in enumerate(selected)}
    result = {m:{} for m in methods}
    for line in (folder/"runs.jsonl").read_text().splitlines():
        batch = json.loads(line)
        h = batch[0]["sha256"]
        i = positions[h]
        if (len({r["cpu"] for r in batch})!=1 or batch[0]["cpu"] not in cfg["cpus"]
                or [r["method"] for r in batch]!=methods[i:]+methods[:i]):
            raise ValueError("CPU or order mismatch")
        verdicts = set()
        for k,r in enumerate(batch):
            method = r["method"]
            if r["sha256"]!=h or h in result[method] or k!=r["order"]:
                raise ValueError("duplicate, mismatched or missing pair")
            status = r["status"]
            if (not 0<r["elapsed_ms"]<=cfg["limit_ms"] or r["cpu_ms"]<0 or r["peak_kib"]<0
                    or status not in (P,V,"UNKNOWN","TIMEOUT")):
                raise ValueError("unexpected worker outcome")
            if status in (P,V):
                verdicts.add(status)
                if not r.get("certificate") or r.get("evidence") not in (
                        ("rule-model",) if status==P else ("trace","segments")):
                    raise ValueError("missing certificate")
            result[method][h] = r
        label = info[h]["label"]
        if label in ("sat","sat_validated"):
            verdicts.add(P)
        elif label=="unsat":
            verdicts.add(V)
        if len(verdicts)>1:
            raise ValueError("contradictory decisions "+h)
    if any(len(records)!=len(selected) for records in result.values()):
        raise ValueError("incomplete run")
    return cfg,result


def replay(data,workers):
    decisions = defaultdict(list)
    for records in data.values():
        for h,r in records.items():
            if r["status"] in (P,V):
                decisions[h].append(r)
    with run.pinned.package(commit=run.COMMIT, source_sha256=run.SOURCE) as pkg, \
            ProcessPoolExecutor(workers, mp_context=get_context("spawn")) as pool:
        jobs = ((h,b,decisions[h]) for h,b in run.chc26.load_dev() if h in decisions)
        results = list(pool.map(partial(replay_task,package=pkg),jobs))
    n = sum(x for x,_ in results)
    if n!=sum(map(len,decisions.values())):
        raise ValueError("incomplete replay")
    print("Frozen E5 replayed",n,"certificates",flush=True)


def solved(rows,kind=None):
    return {h for h,r in rows.items() if r["status"] in ((kind,) if kind else (P,V))}


def stats(records,info,limit):
    groups = defaultdict(list)
    success = solved(records)
    for h in records:
        groups[info[h]["group"]].append(int(h in success))
    times = [r["elapsed_ms"] for r in records.values()]
    return dict(proved=len(solved(records,P)), violated=len(solved(records,V)), solved=len(success),
                rate=100*len(success)/len(records), groups=100*mean(mean(g) for g in groups.values()),
                fast=sum(records[h]["elapsed_ms"]<=1000 for h in success),
                timeouts=sum(r["status"]=="TIMEOUT" for r in records.values()),
                wall=sum(times)/1000, cpu=sum(r["cpu_ms"] for r in records.values())/1000,
                median=median(times), peak=max(r["peak_kib"] for r in records.values())/1024,
                par2=mean(r["elapsed_ms"] if h in success else 2*limit for h,r in records.items())/1000)


def table(info,data):
    f = io.StringIO()
    writer = None
    for h in sorted(next(iter(data.values()))):
        item = dict(sha256=h,**{k:info[h][k] for k in ("input","group","label","shape")})
        for m,records in data.items():
            v = records[h]
            item[m] = v["status"]
            for k in ("elapsed_ms","cpu_ms","peak_kib","reason","phase","queries"):
                item[m+"_"+k] = v.get(k,"")
        if writer is None:
            writer = csv.DictWriter(f,list(item),lineterminator="\n")
            writer.writeheader()
        writer.writerow(item)
    return f.getvalue()


def report(info,data,limit,paired=True):
    lines = ["# CHC-COMP 2026 LIA-Lin 开发集对照","",
             "[逐题表](comparison.csv) · [配置](config.json) · [原始记录与证书](runs.jsonl)","",
             f"每项 {limit/1000:g} 秒，1 GiB，单个逻辑 CPU。进程启动、前端和原规则核验均计入时间。"
             + ("同批同题固定 CPU，轮换方法顺序。" if paired else "第一行使用前一批次归档，时间仅供参考。"),
             "", "| 方法 | 证明 | 检错 | 解决 | 比例 | 组均值 | 1 秒内 | 超时 | 墙钟 s | CPU s | 中位 ms | PAR-2 s | 峰值 MiB |",
             "| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |"]
    for m,records in data.items():
        s = stats(records,info,limit)
        lines.append(("| "+m+" | {proved} | {violated} | {solved} | {rate:.2f}% | {groups:.2f}% | {fast} "
                      "| {timeouts} | {wall:.2f} | {cpu:.2f} | {median:.2f} | {par2:.3f} | {peak:.1f} |").format(**s))
    lines += ["","组均值按划分组等权。1 秒内只统计确定判定。PAR-2 对未决项计两倍上限，墙钟和 CPU 为逐题之和。"]
    base = next(iter(data.values()))
    for m,rows in list(data.items())[1:]:
        common = solved(base)&solved(rows)
        if any(rows[h]["status"]!=base[h]["status"] for h in common):
            raise ValueError("inconsistent outcomes")
        def cost(batch):
            return sum(batch[h]["elapsed_ms"] for h in common)/1000
        lines += ["",f"## {m} 相对首行", "",
                  f"共同解决 {len(common)} 项，累计墙钟由 {cost(base):.2f} 秒变为 {cost(rows):.2f} 秒。",""]
        for status,label in ((P,"证明"),(V,"检错")):
            old,new = solved(base,status), solved(rows,status)
            for verb,diff in (("新增",new-old),("丢失",old-new)):
                names = "、".join(info[h]["input"].split("/")[-1].removesuffix("_000.smt2") for h in sorted(diff))
                lines.append(f"- {verb}{label} {len(diff)} 项"+("，"+names if names else "")+"。")
    return "\n".join(lines)+"\n"


def summarize(folder, *, prior=None, write=False, workers=0):
    info,_,_ = cohort()
    cfg,data = read(folder,info)
    if workers:
        replay(data,workers)
    if prior:
        ref,method = prior
        older,records = read(ref,info)
        if (older["limit_ms"]!=cfg["limit_ms"] or older["ids"]!=cfg["ids"]
                or method in data or older["cpus"]!=cfg["cpus"]):
            raise ValueError("different cohorts or resources")
        data = {method:records[method],**data}
    outputs = {"comparison.csv":table(info,data),"RESULTS.md":report(info,data,cfg["limit_ms"],not prior)}
    for name,s in outputs.items():
        if write:
            (folder/name).write_text(s)
        elif (folder/name).read_text()!=s:
            raise ValueError("changed table "+name)
    sums = "".join(f"{run.base.sha(folder/k)}  {k}\n" for k in (*RAW,*outputs))
    if write:
        (folder/"SHA256SUMS").write_text(sums)
    elif (folder/"SHA256SUMS").read_text()!=sums:
        raise ValueError("changed archive")
    print(outputs["RESULTS.md"])
    return data


if __name__=="__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder",type=Path)
    parser.add_argument("--write",action="store_true")
    parser.add_argument("--prior",nargs=2)
    parser.add_argument("--workers",type=int,default=0)
    args = parser.parse_args()
    prior = (Path(args.prior[0]),args.prior[1]) if args.prior else None
    summarize(args.folder,prior=prior,write=args.write,workers=args.workers)
