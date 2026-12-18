"""Reproduce the paired 805-input comparison and replay using frozen pre-change code."""

from __future__ import annotations

import argparse
import csv
import json
import shutil
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor
from functools import partial
from multiprocessing import get_context
from pathlib import Path
from statistics import median

from . import chc_relation_cert as run, chc_reserve_report as prev, chc_report as old
from . import chc_reserve_gap as gap, chc_reserve_certificates as direct
from . import chc_layers as bench, chc_baseline as base, pinned
from .chc_guarded_report import change
from .chc_layers_report import line, solved, delta
from .chc_ranked_report import replay_one
from .chc_relation_cert import E, A, METHODS, PREFIX

HIST = "archived"
ALL = HIST,E,A
NAMES = {HIST:"历史 E",E:"同批 E",A:"A 关系证书"}
TRIALS = 3
CHECK_WORKERS = 6
RAW = ("settings.json","runs.csv")
FILES = (*RAW,"checks.csv","comparison.csv","RESULTS.md")
EXTRA = (*bench.FIELDS,"trial")


def targets(parent):
    folder = gap.ARCHIVE
    cert = folder/"certificates.json"
    if f"{base.sha(cert)}  {cert.name}" not in (folder/"SHA256SUMS").read_text().splitlines():
        raise ValueError("changed diagnostic candidates")
    evidence = json.loads(cert.read_text())
    found = {h for h,results in evidence["checks"].items() if "valid" in results}
    if len(found)!=5 or any(parent[h]["status"]!="TIMEOUT" for h in found):
        raise ValueError("unexpected targets")
    return found


def config(folder,previous):
    cfg = json.loads((folder/"settings.json").read_text())
    if set(cfg)!=set(METHODS) or cfg[E]["solver_sha256"]!=run.SOURCE:
        raise ValueError("wrong baseline or methods")
    expected = dict(runner_sha256=base.sha(Path(run.__file__)),
                    settings_sha256=base.sha(Path(run.chc_portfolio.__file__)),
                    worker_sha256=base.sha(Path(bench.__file__)),timer_sha256=base.sha(Path(base.__file__)),
                    upstream=run.chc26.src.REVISION,dev_sha256=run.chc26.PARTITIONS["dev"],
                    z3_sha256=previous[E]["z3_sha256"],timeout_ms=base.LIMIT_MS,
                    address_space=base.LIMIT_AS,order="rotate-by-input")
    for m,v in cfg.items():
        if v["method"]!=m or any(v[k]!=val for k,val in expected.items()):
            raise ValueError("different runner or limits")
        if not 1<=v["workers"]<=v["cpus"] or any(
                v[k]!=val for k,val in cfg[E].items() if k not in ("method","solver_sha256")):
            raise ValueError("mismatched settings")
    return cfg


def validate_row(r):
    if r["status"] not in ("PROVED","VIOLATED","TIMEOUT","UNKNOWN"):
        raise ValueError("unexpected worker outcome: "+r["reason"])
    if r["certificate"].startswith(PREFIX):
        if r["status"]!="PROVED" or r["method"]!=A or r["phase"]!="location":
            raise ValueError("misattributed relation model")
        terms = json.loads(r["certificate"][len(PREFIX):])
        if type(terms)!=list or len(terms)<2 or not all(type(t) is str and t for t in terms):
            raise ValueError("invalid relation list")


def rows(ids,m,records):
    checked = prev.prior.check_rows(ids,m,records)
    for r in checked.values():
        validate_row(r)
    return checked


def load(folder):
    csv.field_size_limit(4<<20)
    parent = prev.run.ARCHIVE
    if prev.manifest(parent)!=(parent/"SHA256SUMS").read_text():
        raise ValueError("changed E archive")
    settings,info,history,*_ = prev.load(parent)
    cfg = config(folder,settings)
    data = {HIST:history[E]}
    records = list(old.read_table(folder/"runs.csv",bench.FIELDS))
    order = [(h,m) for h,_,m in run.schedule((h,None) for h in sorted(info))]
    if [(r["sha256"],r["method"]) for r in records]!=order:
        raise ValueError("missing, duplicated or reordered rows")
    for m in METHODS:
        data[m] = rows(info,m,(r for r in records if r["method"]==m))
    _,_,external = old.load(old.ARCHIVE)
    labels = {r["sha256"]:r["label"] for r in old.read_table(old.ARCHIVE/"references.csv",old.REFERENCES)}
    for h in info:
        if old.conflicts({**external[h],**{m:data[m][h] for m in ALL}},labels[h]):
            raise ValueError("conflicting decision "+h)
    remaining = {m:len(prev.native.select_gap(data[m],external)) for m in ALL}
    return cfg,info,data,targets(data[HIST]),remaining,external,labels


def selected(data,fixed):
    return set(fixed) | {h for h in data[E] if len({data[m][h]["status"] for m in ALL})>1}


def schedule(ids):
    for t in range(TRIALS):
        for j,h in enumerate(sorted(ids,reverse=bool(t%2))):
            for m in (METHODS if (t+j)%2==0 else METHODS[::-1]):
                yield h,m,t+1


def repeat(inputs):
    cfg,_,data,fixed,*_ = inputs
    ids = selected(data,fixed)
    source = {h:b for h,b in run.chc26.load_dev() if h in ids}
    with run.packages() as pkgs:
        if run.config(pkgs,cfg[E]["workers"])!=cfg:
            raise ValueError("solver or environment changed after main run")

        def job(item):
            h,m,t = item
            return dict(bench.evaluate((h,source[h]),method=m,package=pkgs[m]),trial=t)

        with ThreadPoolExecutor(min(CHECK_WORKERS,cfg[E]["workers"])) as pool:
            jobs = list(schedule(ids))
            for t in range(1,TRIALS+1):
                print(f"Repeat {t}/{TRIALS}, {len(ids)} paired inputs",flush=True)
                yield from pool.map(job,[v for v in jobs if v[2]==t])


def validate(inputs,checks):
    _,_,data,fixed,_,external,labels = inputs
    ids = selected(data,fixed)
    if [(r["sha256"],r["method"],int(r["trial"])) for r in checks]!=list(schedule(ids)):
        raise ValueError("incomplete stability checks")
    pairs = {(m,h):[] for h in ids for m in METHODS}
    for m in METHODS:
        for t in range(1,TRIALS+1):
            batch = (r for r in checks if r["method"]==m and int(r["trial"])==t)
            for h,r in rows(ids,m,batch).items():
                pairs[m,h].append(r)
    for h in ids:
        votes = {**external[h],**{m:data[m][h] for m in ALL}}
        votes.update({(m,i):r for m in METHODS for i,r in enumerate(pairs[m,h])})
        if old.conflicts(votes,labels[h]):
            raise ValueError("repeat conflict")
    return pairs


def replay_task(item,*,package):
    h,b,decisions = item
    models,regular = [],[]
    for r in decisions:
        if r["certificate"].startswith(PREFIX):
            models.append(dict(terms=json.loads(r["certificate"][len(PREFIX):])))
        else:
            regular.append((False,r))
    if regular:
        n,_ = replay_one((h,b,regular),package=package)
        if n!=len(regular):
            raise ValueError("missing ordinary decision")
    if models:
        _,result = direct.verify_one((h,b,models),package=package)
        if result!=["valid"]*len(models):
            raise ValueError("failed frozen Horn replay "+h)
    return len(decisions),len(models)


def replay(inputs,checks,workers):
    _,info,data,*_ = inputs
    by_id = {h:[data[m][h] for m in METHODS if old.decision(data[m][h])] for h in info}
    for r in checks:
        if old.decision(r):
            by_id[r["sha256"]].append(r)
    with pinned.package(commit=run.COMMIT,source_sha256=run.SOURCE) as pkg, \
            ProcessPoolExecutor(workers,mp_context=get_context("spawn")) as pool:
        jobs = ((h,b,by_id[h]) for h,b in run.chc26.load_dev() if by_id[h])
        results = list(pool.map(partial(replay_task,package=pkg),jobs))
    n,models = map(sum,zip(*results))
    if n!=sum(map(len,by_id.values())):
        raise ValueError("incomplete replay")
    print("Replayed",n,"decisions including",models,"relation models on",run.COMMIT[:7],flush=True)


def comparison(inputs,pairs):
    _,info,data,fixed,*_ = inputs
    for h in sorted(info):
        row = {k:info[h][k] for k in ("sha256","input","shape","family","group")}
        row["target"] = int(h in fixed)
        for m in ALL:
            r = data[m][h]
            row[m] = r["status"]
            row[m+"_phase"] = prev.prior.stage(r)
            for k in ("elapsed_ms","import_ms","queries","rounds"):
                row[m+"_"+k] = r[k]
        row["relation_model"] = int(data[A][h]["certificate"].startswith(PREFIX))
        row["proof_change"] = change(row[E],row[A],"PROVED")
        row["violation_change"] = change(row[E],row[A],"VIOLATED")
        for m in METHODS:
            row[m+"_repeats"] = sum(map(old.decision,pairs[m,h])) if (m,h) in pairs else ""
        yield row


def render(inputs,checks,pairs):
    cfg,info,data,fixed,remaining,*_ = inputs
    workers = cfg[E]["workers"]
    ids = selected(data,fixed)
    measures = {m:old.measure(list(data[m].values())) for m in ALL}
    models = {h for h in info if data[A][h]["certificate"].startswith(PREFIX)}
    out = ["# CHC-COMP 2026 LIA-Lin 开发集 · 逐关系 SMT 证书","",
           "[逐项结果](comparison.csv) · [主测与证书](runs.csv) · [稳定性复测](checks.csv) · [环境与指纹](settings.json)","",
           f"对同一批 805 个开发输入轮换提交 E（`{run.COMMIT[:7]}`）和 A（`relation-cert`），共享 {workers} 个并发槽。"
           "单项时限 10 秒，地址空间 1 GiB。累计时间为各次端到端墙钟之和。历史 E 是上轮正式结果，"
           "时间差以同批 E 为主。外部差集取归档 Spacer 或 Golem 证明、本版未证明的输入。未运行最终留出集。",
           "","## 完整开发集","",
           line("版本","证明","检错","解决","解决率","超时","其他未决","外部差集","累计秒","平均 ms","PAR-2 ms"),
           line("---",*(["---:"]*10))]
    for m in ALL:
        t = measures[m]
        c = t["counts"]
        out.append(line(NAMES[m],c["PROVED"],c["VIOLATED"],t["solved"],f'{t["solved"]/len(info):.2%}',
                        c["TIMEOUT"],len(info)-t["solved"]-c["TIMEOUT"],remaining[m],
                        f'{t["elapsed"]:.2f}',f'{t["mean"]:.1f}',f'{t["par2"]:.1f}'))
    out += ["","按输入摘要和判定类型逐项配对。PAR-2 对未解输入计 20 秒。","",
            line("比较","保留证明","新证明","丢证明","保留检错","新检错","丢检错","累计秒变化","变化率"),
            line("---",*(["---:"]*8))]
    for x,y in ((E,A),(HIST,E),(HIST,A)):
        d = measures[y]["elapsed"]-measures[x]["elapsed"]
        out.append(line(NAMES[x]+" → "+NAMES[y],*(v for s in old.DECISIONS for v in delta(data[x],data[y],s)),
                        f"{d:+.2f}",f'{d/measures[x]["elapsed"]:+.2%}'))
    out += ["","## 五个预先选定的目标","",
            "从[前次诊断](../reserve-gap/RESULTS.md)取原始 Z3 解释离线核验通过的 5 个输入。"
            "主测只传递程序，历史公式不参与搜索。表中时间为 A 主测墙钟，复测列是成功次数。","",
            line("程序","同批 E","A","阶段","A 秒","使用新证书","E 复测","A 复测"),
            line("---","---","---","---","---:","---","---:","---:")]
    def wins(m,h):
        return sum(map(old.decision,pairs[m,h]))

    def item(h):
        a = data[A][h]
        return line("`"+info[h]["input"]+"`",data[E][h]["status"],a["status"],
                    prev.prior.stage(a) or "—",f'{float(a["elapsed_ms"])/1000:.3f}',"是" if h in models else "否",
                    *(f"{wins(m,h)}/{TRIALS}" for m in METHODS))
    out.extend(item(h) for h in sorted(fixed,key=lambda h:info[h]["input"]))
    out += ["","## 按程序结构对照","",
            line("结构","数量","E 证明","A 证明","新增证明","丢失证明","E 检错","A 检错","新证书","E 秒","A 秒"),
            line("---",*(["---:"]*10))]
    shapes = (("multi","多关系"),("mixed","布尔混合"),("integer","纯整数"))
    for shape,name in shapes:
        group = {h for h,r in info.items() if r["shape"]==shape}
        proof,bug = [[group & solved(data[m],s) for m in METHODS] for s in old.DECISIONS]
        out.append(line(name,len(group),*map(len,proof),len(proof[1]-proof[0]),len(proof[0]-proof[1]),
                        *map(len,bug),len(group&models),
                        *(f'{sum(float(data[m][h]["elapsed_ms"]) for h in sorted(group))/1000:.2f}' for m in METHODS)))
    common = solved(data[A]) & solved(data[E])
    out += ["","## 成本分解","",
            line("共同解决的程序","项数","E 秒","A 秒","E 中位 ms","A 中位 ms","E 查询","A 查询"),
            line("---",*(["---:"]*7))]
    for name,group in [("全部",common),("新证书",common&models),("其他",common-models),
                       ("检错",common&solved(data[A],"VIOLATED"))]:
        if not group:
            continue
        times = [[float(data[m][h]["elapsed_ms"]) for h in sorted(group)] for m in METHODS]
        out.append(line(name,len(group),*(f"{sum(ts)/1000:.2f}" for ts in times),
                        *(f"{median(ts):.1f}" for ts in times),
                        *(sum(int(data[m][h]["queries"] or 0) for h in group) for m in METHODS)))
    out += ["","查询数使用求解器上报计数，不含外部重放。新证书分组依据 A 输出确定，检错是其他组的子集。"
            "新证书只用于多关系位置搜索。单关系和早期 BMC 的波动不能直接归因于证书转换。",
            "","## 稳定性复测","",
            f"固定目标与历史 E、同批 E、A 判定有差异的输入取并集，共 {len(ids)} 项，每版额外独立运行 {TRIALS} 轮。"
            f"复测共享 {min(CHECK_WORKERS,workers)} 个槽，轮换程序和方法顺序，保持单项限额。只报告选中样本，不回填主测。","",
            line("版本","全部成功","出现波动","全部未决","目标成功次数","全部成功次数"),
            line("---",*(["---:"]*5))]
    for m in METHODS:
        values = [wins(m,h) for h in ids]
        out.append(line(NAMES[m],values.count(TRIALS),sum(0<n<TRIALS for n in values),values.count(0),
                        f"{sum(wins(m,h) for h in fixed)}/{len(fixed)*TRIALS}",f"{sum(values)}/{len(ids)*TRIALS}"))
    out += ["","### 其余有变化的输入","",
            line("程序","历史 E","同批 E","A","E 复测","A 复测"),
            line("---","---","---","---","---:","---:")]
    for h in sorted(ids-fixed,key=lambda h:info[h]["input"]):
        out.append(line("`"+info[h]["input"]+"`",*(data[m][h]["status"] for m in ALL),
                        *(f"{wins(m,h)}/{TRIALS}" for m in METHODS)))
    decisions = sum(len(solved(data[m])) for m in METHODS)+sum(map(old.decision,checks))
    total_models = len(models)+sum(r["certificate"].startswith(PREFIX) for r in checks)
    out += ["",f"主测与复测共 {decisions} 份确定结论经独立核验，其中 {total_models} 份为逐关系 SMT 证书。"
            "用冻结 E 的 CHC 前端重放旧格式和错误路径。新格式沿用此前诊断的逐规则检查器，"
            "直接在原始关系参数上代入 SMT 项，不调用 A 的证书读取器。"]
    return "\n".join(out)+"\n"


def generated(inputs,checks):
    pairs = validate(inputs,checks)
    records = list(comparison(inputs,pairs))
    return {"comparison.csv":old.csv_text(tuple(records[0]),records),"RESULTS.md":render(inputs,checks,pairs)}


def manifest(root):
    return "".join(f"{base.sha(root/name)}  {name}\n" for name in FILES)


def archive(root,dest,workers):
    if dest.exists() and any(dest.iterdir()):
        raise FileExistsError("choose an empty archive")
    inputs = load(root)
    cache = root/"checks.csv"
    stamp = root/"checks.sha256"
    raw = "".join(base.sha(root/name) for name in RAW)
    if cache.exists() and stamp.exists():
        if stamp.read_text()!=raw+base.sha(cache):
            raise ValueError("changed primary output or repeats")
    else:
        cache.write_text(old.csv_text(EXTRA,repeat(inputs)),encoding="utf-8")
        stamp.write_text(raw+base.sha(cache))
    checks = list(old.read_table(cache,EXTRA))
    files = generated(inputs,checks)
    replay(inputs,checks,workers)
    dest.mkdir(parents=True,exist_ok=True)
    for name in (*RAW,"checks.csv"):
        shutil.copyfile(root/name,dest/name)
    for name,content in files.items():
        (dest/name).write_text(content,encoding="utf-8")
    (dest/"SHA256SUMS").write_text(manifest(dest))


def audit(root,workers=0):
    inputs = load(root)
    checks = list(old.read_table(root/"checks.csv",EXTRA))
    files = generated(inputs,checks)
    if manifest(root)!=(root/"SHA256SUMS").read_text() or any(
            (root/k).read_text(encoding="utf-8")!=v for k,v in files.items()):
        raise ValueError("changed archive")
    if workers:
        replay(inputs,checks,workers)
    print(f"Verified 805 pairs and {len(checks)} supplemental checks")


if __name__=="__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive",type=Path,default=run.ARCHIVE)
    parser.add_argument("--from-run",type=Path)
    parser.add_argument("--workers",type=int,default=8)
    parser.add_argument("--replay",action="store_true")
    args = parser.parse_args()
    if args.workers<1:
        parser.error("invalid worker count")
    if args.from_run:
        archive(args.from_run,args.archive,args.workers)
    audit(args.archive,args.workers if args.replay else 0)
