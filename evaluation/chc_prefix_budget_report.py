"""Audit and replay the 805-way development comparison under a common wall limit."""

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

from . import chc_prefix_budget as run, chc_relation_cert_report as previous
from . import chc_layers as bench, chc_baseline as base, chc_report as old, pinned
from .chc_guarded_report import change
from .chc_layers_report import line, solved, delta
from .chc_prefix_budget import E, A, B, METHODS
from . import chc_native_gap as native, chc_refinement_report as refinement
from .chc_relation_cert_report import RAW, EXTRA, FILES, replay_task
from . import chc_prefix_stages as probe

HE, HA = "archived-E", "archived-A"
ALL = HE, HA, E, A, B
NAMES = {HE:"历史 E", HA:"历史 A", E:"同批 E", A:"同批 A", B:"B 预算调整"}
TRIALS = 3


def config(folder, prior):
    cfg = json.loads((folder/"settings.json").read_text())
    if set(cfg) != set(METHODS):
        raise ValueError("expected three profiles")
    if (cfg[E]["solver_sha256"] != run.SOURCE or cfg[A]["solver_sha256"] != run.A_SOURCE
            or cfg[A]["solver_sha256"] != prior[A]["solver_sha256"]):
        raise ValueError("wrong frozen solver")
    # All three use the same historical timer, worker, input set and Z3 binary.
    shared = dict(prior[A], runner_sha256=base.sha(Path(run.__file__)),
                  workers=cfg[E]["workers"], cpus=cfg[E]["cpus"],
                  python=cfg[E]["python"], system=cfg[E]["system"])
    if not 1 <= shared["workers"] <= shared["cpus"]:
        raise ValueError("invalid parallelism")
    for m in METHODS:
        if cfg[m] != dict(shared, method=m, solver_sha256=cfg[m]["solver_sha256"]):
            raise ValueError("different runner, environment or limits")
    return cfg


def rows(ids, method, records):
    checked = refinement.check_rows(ids, method, records)
    for r in checked.values():
        previous.validate_row(dict(r, method=A) if method == B else r)
    return checked


def load(root):
    csv.field_size_limit(4 << 20)
    parent = previous.run.ARCHIVE
    if previous.manifest(parent) != (parent/"SHA256SUMS").read_text():
        raise ValueError("changed A archive")
    prior, info, history, targets, _, external, labels = previous.load(parent)
    cfg = config(root, prior)
    records = list(old.read_table(root/"runs.csv", bench.FIELDS))
    order = [(h,m) for h,_,m in run.schedule((h,None) for h in sorted(info))]
    if [(r["sha256"],r["method"]) for r in records] != order:
        raise ValueError("missing, duplicated or reordered rows")
    data = {HE:history[previous.HIST], HA:history[A]}
    for m in METHODS:
        data[m] = rows(info, m, (r for r in records if r["method"] == m))
    for h in info:
        if old.conflicts({**external[h], **{m:data[m][h] for m in ALL}}, labels[h]):
            raise ValueError("conflicting verdict "+h)
    prior_changes = previous.selected(history,targets)
    return cfg, info, data, targets, prior_changes, external, labels


def selected(inputs):
    _, info, data, targets, previous_changes, *_ = inputs
    return targets | previous_changes | {
        h for h in info if len({data[m][h]["status"] for m in ALL}) > 1}


def schedule(ids):
    for t in range(TRIALS):
        for i,h in enumerate(sorted(ids, reverse=bool(t%2))):
            start = (i+t) % len(METHODS)
            for method in METHODS[start:]+METHODS[:start]:
                yield h,method,t+1


def repeat(inputs):
    cfg = inputs[0]
    ids = selected(inputs)
    source = {h:b for h,b in run.chc26.load_dev() if h in ids}
    workers = cfg[E]["workers"]
    with run.packages() as pkgs:
        if run.config(pkgs,workers) != cfg:
            raise ValueError("solver or environment changed after main run")

        def job(item):
            h,m,t = item
            return dict(bench.evaluate((h,source[h]),method=m,package=pkgs[m]),trial=t)

        with ThreadPoolExecutor(workers) as pool:
            jobs = list(schedule(ids))
            for t in range(1, TRIALS+1):
                print(f"Repeat {t}/{TRIALS}, {len(ids)} inputs x 3 methods",flush=True)
                yield from pool.map(job,[v for v in jobs if v[2]==t])


def validate(inputs, checks):
    _, _, data, _, _, external, labels = inputs
    ids = selected(inputs)
    if [(r["sha256"],r["method"],int(r["trial"])) for r in checks] != list(schedule(ids)):
        raise ValueError("incomplete stability checks")
    pairs = {(m,h):[] for h in ids for m in METHODS}
    for m in METHODS:
        for t in range(1, TRIALS+1):
            batch = (r for r in checks if r["method"]==m and int(r["trial"])==t)
            for h,r in rows(ids,m,batch).items():
                pairs[m,h].append(r)
    for h in ids:
        votes = {**external[h], **{m:data[m][h] for m in ALL}}
        votes.update({(m,i):r for m in METHODS for i,r in enumerate(pairs[m,h])})
        if old.conflicts(votes, labels[h]):
            raise ValueError("repeat conflict "+h)
    return pairs


def replay(inputs, checks, workers):
    _,info,data,*_ = inputs
    by_id = {h:[data[m][h] for m in METHODS if old.decision(data[m][h])] for h in info}
    for r in checks:
        if old.decision(r):
            by_id[r["sha256"]].append(r)
    with pinned.package(commit=run.COMMIT,source_sha256=run.SOURCE) as pkg, \
            ProcessPoolExecutor(workers,mp_context=get_context("spawn")) as pool:
        jobs = ((h,b,by_id[h]) for h,b in run.chc26.load_dev() if by_id[h])
        results = list(pool.map(partial(replay_task,package=pkg), jobs))
    n,models = map(sum,zip(*results))
    if n != sum(map(len,by_id.values())):
        raise ValueError("incomplete replay")
    print("Replayed",n,"decisions including",models,"relation models on",run.COMMIT[:7],flush=True)


def comparison(inputs, pairs):
    _,info,data,targets,prior,*_ = inputs
    for h in sorted(info):
        row = {k:info[h][k] for k in ("sha256","input","shape","family","group")}
        row.update(target=int(h in targets), prior_change=int(h in prior))
        for m in ALL:
            r = data[m][h]
            row[m] = r["status"]
            row[m+"_phase"] = refinement.stage(r)
            for k in ("elapsed_ms","import_ms","ice_ms","queries","rounds"):
                row[m+"_"+k] = r[k]
            if m != B:
                for verdict in old.DECISIONS:
                    row[m+"_"+verdict+"_change"] = change(row[m],data[B][h]["status"],verdict)
        for m in METHODS:
            row[m+"_repeats"] = sum(map(old.decision,pairs[m,h])) if (m,h) in pairs else ""
        yield row


def render(inputs, checks, pairs):
    cfg,info,data,targets,prior,external,_ = inputs
    workers = cfg[E]["workers"]
    ids = selected(inputs)
    measures = {m:old.measure(list(data[m].values())) for m in ALL}

    def wins(m,h):
        return sum(map(old.decision, pairs[m,h]))

    def ms(m,group,k="elapsed_ms"):
        return [float(data[m][h][k]) for h in sorted(group)]

    out = ["# CHC-COMP 2026 LIA-Lin 开发集 · 按早期 BMC 进度分配预算","",
           "[逐项对照](comparison.csv) · [主测与证据](runs.csv) · [稳定性复测](checks.csv) · [环境与指纹](settings.json)","",
           f"同批 E 取自 `{run.COMMIT[:7]}`，A 取自 `{run.A_COMMIT[:7]}`，B 为 `prefix-budget`。"
           f"每个程序轮换三版提交顺序，共享 {workers} 个并发槽。每次独立进程、墙钟 10 秒、地址空间 1 GiB。"
           "从启动到最终核验均计时。历史 E、A 来自两次不同的 12 槽实验，只用于核对原有结论。未运行最终留出集。",
           "","## 完整开发集","",
           line("版本","证明","检错","解决","解决率","超时","其他未决","外部差集","累计秒","平均 ms","PAR-2 ms"),
           line("---",*(["---:"]*10))]
    for m in ALL:
        t = measures[m]
        c = t["counts"]
        gap = len(native.select_gap(data[m],external))
        out.append(line(NAMES[m],c["PROVED"],c["VIOLATED"],t["solved"],f'{t["solved"]/len(info):.2%}',
                        c["TIMEOUT"],len(info)-t["solved"]-c["TIMEOUT"],gap,
                        f'{t["elapsed"]:.2f}',f'{t["mean"]:.1f}',f'{t["par2"]:.1f}'))
    out += ["","外部差集为归档 Spacer 或 Golem 证明、本版未证明的输入数。时间为各任务墙钟之和，PAR-2 对未解决程序计 20 秒。","",
            line("对照 → B","保留证明","新增证明","丢失证明","保留检错","新增检错","丢失检错","累计秒变化","变化率"),
            line("---",*(["---:"]*8))]
    for m in (E,A,HE,HA):
        d = measures[B]["elapsed"]-measures[m]["elapsed"]
        out.append(line(NAMES[m],*(v for s in old.DECISIONS for v in delta(data[m],data[B],s)),
                        f"{d:+.2f}",f'{d/measures[m]["elapsed"]:+.2%}'))
    out += ["","## 五个预先选定的目标","",
            "目标取自[冻结 E 的候选诊断](../reserve-gap/RESULTS.md)。每次都从开发集原始 CHC 搜索。表中的时间为主测墙钟，成功次数为额外复测。","",
            line("程序","E","A","B","E 秒","A 秒","B 秒","E 复测","A 复测","B 复测"),
            line("---","---","---","---",*(["---:"]*6))]
    for h in sorted(targets,key=lambda h:info[h]["input"]):
        out.append(line("`"+info[h]["input"]+"`",*(data[m][h]["status"] for m in METHODS),
                        *(f'{float(data[m][h]["elapsed_ms"])/1000:.3f}' for m in METHODS),
                        *(f"{wins(m,h)}/{TRIALS}" for m in METHODS)))
    out += ["","## 结构与开销","",
            line("结构","项数","E 证明","A 证明","B 证明","E 检错","A 检错","B 检错","E 秒","A 秒","B 秒"),
            line("---",*(["---:"]*10))]
    for shape,name in (("multi","多关系"),("mixed","单关系布尔混合"),("integer","单关系纯整数")):
        group = {h for h,r in info.items() if r["shape"]==shape}
        out.append(line(name,len(group),*(len(group & solved(data[m],s)) for s in old.DECISIONS for m in METHODS),
                        *(f'{sum(ms(m,group))/1000:.2f}' for m in METHODS)))
    common = set.intersection(*(solved(data[m]) for m in METHODS))
    out += ["",f"以下固定同批三版均解决的 {len(common)} 项。导入含 CHC 等价性检查。ICE、查询与轮数取求解器返回计数，"
            "查询不含外部重放，分阶段时间不覆盖进程启动等全部费用。","",
            line("版本","总秒","中位 ms","导入秒","导入中位 ms","扣除导入后秒","ICE 秒","查询","轮数"),
            line("---",*(["---:"]*8))]
    for m in METHODS:
        wall,front,ice = [ms(m,common,k) for k in ("elapsed_ms","import_ms","ice_ms")]
        out.append(line(NAMES[m], f"{sum(wall)/1000:.2f}",f"{median(wall):.1f}",f"{sum(front)/1000:.2f}",
                        f"{median(front):.1f}", f"{(sum(wall)-sum(front))/1000:.2f}",f"{sum(ice)/1000:.2f}",
                        *(sum(int(data[m][h][k]) for h in common) for k in ("queries","rounds"))))
    out += ["","按同批 A 的获解阶段拆分三版共同解决项。末列含启动、BMC 探测、结果核验等，"
            "仅用总耗时扣除导入和 ICE，不能单独视为 BMC 计时。","",
            line("A 阶段","项数","A 秒","B 秒","B − A 导入秒","B − A ICE 秒","B − A 其他秒"),
            line("---",*(["---:"]*6))]
    for phase in sorted({data[A][h]["phase"] for h in common}):
        group = {h for h in common if data[A][h]["phase"] == phase}
        costs = {m:[sum(ms(m,group,k))/1000 for k in ("elapsed_ms","import_ms","ice_ms")] for m in (A,B)}
        total,front,ice = [y-x for x,y in zip(costs[A],costs[B])]
        out.append(line(phase,len(group),f"{costs[A][0]:.2f}",f"{costs[B][0]:.2f}",
                        f"{front:+.2f}",f"{ice:+.2f}",f"{total-front-ice:+.2f}"))
    out += ["","## 复测稳定性","",
            f"固定纳入[上一轮](../relation-cert/RESULTS.md)的 {len(prior)} 项波动样本与五个目标，"
            f"再并入本轮及历史判定有差异的输入，共 {len(ids)} 项。每种方法额外各跑 {TRIALS} 轮，"
            f"仍用 {workers} 个并发槽，反转输入顺序并轮换三版。复测不回填主测，样本有选择偏差。",
            "",line("范围","版本","输入数","三次成功","时成时败","全部未决","成功次数"),
            line("---","---",*(["---:"]*5))]
    for name,group in (("全部复测",ids),("上一轮波动",prior),("目标",targets),("去掉目标",ids-targets)):
        for m in METHODS:
            w = [wins(m,h) for h in group]
            out.append(line(name,NAMES[m],len(group),w.count(TRIALS),sum(0<v<TRIALS for v in w),w.count(0),
                            f"{sum(w)}/{len(group)*TRIALS}"))
    out += ["","### B 丢失的结论在复测中恢复了多少","",
            line("对照","判定","主测丢失","B 三次恢复","B 部分恢复","B 仍未恢复","对照成功次数","B 成功次数"),
            line("---","---",*(["---:"]*6))]
    for m in (E,A,HE,HA):
        for s in old.DECISIONS:
            group = solved(data[m],s) - solved(data[B],s)
            if not group:
                continue
            w = [wins(B,h) for h in group]
            ctrl = f"{sum(wins(m,h) for h in group)}/{len(w)*TRIALS}" if m in METHODS else "—"
            out.append(line(NAMES[m],s,len(w),w.count(TRIALS),sum(0<v<TRIALS for v in w),w.count(0),
                            ctrl,f"{sum(w)}/{len(w)*TRIALS}"))
    out += ["","### 复测逐项结果","",
            line("程序",*(NAMES[m] for m in ALL),"E 复测","A 复测","B 复测"),
            line("---",*(["---"]*5),"---:","---:","---:")]
    for h in sorted(ids,key=lambda h:info[h]["input"]):
        out.append(line("`"+info[h]["input"]+"`",*(data[m][h]["status"] for m in ALL),
                        *(f"{wins(m,h)}/{TRIALS}" for m in METHODS)))
    decisions = sum(len(solved(data[m])) for m in METHODS)+sum(map(old.decision,checks))
    out += ["",f"主测与复测的 {decisions} 份确定结论全部经冻结 E 前端核验。逐关系证书用独立检查器"
            "代入原始 Horn 规则，普通证明与具体错误路径使用 E 重放。未发现相反判定。"]
    return "\n".join(out)+"\n"


def stage_report(inputs, stages):
    cfg,info,data,_,prior,external,labels = inputs
    if [(r["sha256"],r["profile"]) for r in stages] != list(probe.schedule(prior,A,B)):
        raise ValueError("missing or reordered stage measurements")
    profiles = (A,probe.FRONT,B)
    rows = {m:{} for m in profiles}
    for r in stages:
        h = r["sha256"]
        if r["input"] != info[h]["input"] or r["status"] not in ("PROVED","VIOLATED","UNKNOWN","TIMEOUT"):
            raise ValueError("invalid diagnostic record")
        grant = sum(float(r[k] or 0) for k in ("location_grant_ms","pairs_grant_ms"))
        if not 0 <= grant <= 1500 or (grant and (r["profile"]!=B or r["prefix_complete"]!="1")):
            raise ValueError("invalid transfer from BMC")
        rows[r["profile"]][h] = r
    for h in prior:
        votes = dict(external[h], main=data[B][h], **{m:rows[m][h] for m in profiles})
        if old.conflicts(votes,labels[h]):
            raise ValueError("diagnostic conflict "+h)
    common = set.intersection(*(solved(rows[m]) for m in profiles))
    recorded = {h for h in prior if all(rows[m][h]["prefix_ms"] and rows[m][h]["import_ms"] for m in profiles)}
    out = ["","## 分阶段检查","",
           f"额外在上轮预先固定的 {len(prior)} 项上各执行一次 A、仅前端优化和 B。中间版使用 B 的源码和 A 的求解模式。"
           f"同样为 {cfg[E]['workers']} 槽、10 秒、1 GiB。记录阶段时间会引入额外开销。诊断不计入主测与复测。",
           "","[诊断记录](stages.csv)中的空值表示未进入该阶段或进程未能返回数据。"
           f"第一张表只统计三版均有前缀与导入记录的 {len(recorded)} 项。新增额度指证明阶段获准延长的时间上限，未用完的部分不计作耗时。","",
           line("版本","导入秒","早期 BMC 秒","完整排除前缀","前缀超 500 ms","延长位置阶段","延长析取阶段","新增额度合计秒"),
           line("---",*(["---:"]*7))]
    names = {A:"A",probe.FRONT:"仅前端优化",B:"B"}
    for m in profiles:
        subset = [rows[m][h] for h in sorted(recorded)]
        grants = [[float(r[k+"_grant_ms"] or 0) for r in subset] for k in ("location","pairs")]
        out.append(line(names[m],*(f"{sum(float(r[k]) for r in subset)/1000:.2f}" for k in ("import_ms","prefix_ms")),
                        sum(r["prefix_complete"]=="1" for r in subset),sum(float(r["prefix_ms"])>500 for r in subset),
                        *(sum(v>0 for v in group) for group in grants),f"{sum(map(sum,grants))/1000:.2f}"))
    out += ["",f"第二张表仅比较三版共同解决的 {len(common)} 项，探测时间包含早期 BMC，未重复相加。","",
            line("版本","导入秒","全部探测秒","ICE 秒","末段搜错秒","原规则核验秒"),line("---",*(["---:"]*5))]
    for m in profiles:
        out.append(line(names[m],*(f"{sum(float(rows[m][h][k]) for h in sorted(common))/1000:.2f}"
                        for k in ("import_ms","probe_ms","ice_ms","completion_ms","check_ms"))))
    return "\n".join(out)+"\n"


def manifest(root):
    return "".join(f"{base.sha(root/name)}  {name}\n" for name in (*FILES, "stages.csv"))


def generated(inputs,checks,stages):
    pairs = validate(inputs,checks)
    records = list(comparison(inputs,pairs))
    return {"comparison.csv":old.csv_text(tuple(records[0]),records),"RESULTS.md":render(inputs,checks,pairs)+stage_report(inputs,stages)}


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
    validate(inputs, checks)
    trace, saved = root/"stages.csv", root/"stages.sha256"
    fingerprint = raw+base.sha(Path(probe.__file__))
    if trace.exists() and saved.exists():
        if saved.read_text()!=fingerprint+base.sha(trace):
            raise ValueError("changed stage measurements")
    else:
        print("Collecting paired frontend and scheduling diagnostics",flush=True)
        trace.write_text(old.csv_text(probe.FIELDS,probe.diagnostic(root)),encoding="utf-8")
        saved.write_text(fingerprint+base.sha(trace))
    files = generated(inputs,checks,list(old.read_table(trace,probe.FIELDS)))
    replay(inputs,checks,workers)
    dest.mkdir(parents=True,exist_ok=True)
    for name in (*RAW,"checks.csv","stages.csv"):
        shutil.copyfile(root/name,dest/name)
    for name,content in files.items():
        (dest/name).write_text(content,encoding="utf-8")
    (dest/"SHA256SUMS").write_text(manifest(dest))


def audit(root,workers=0):
    inputs = load(root)
    checks = list(old.read_table(root/"checks.csv",EXTRA))
    files = generated(inputs,checks,list(old.read_table(root/"stages.csv",probe.FIELDS)))
    if manifest(root)!=(root/"SHA256SUMS").read_text() or any(
            (root/k).read_text(encoding="utf-8")!=v for k,v in files.items()):
        raise ValueError("changed archive")
    if workers:
        replay(inputs,checks,workers)
    print(f"Verified 805 triples and {len(checks)} supplemental checks")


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
