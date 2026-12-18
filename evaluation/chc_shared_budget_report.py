"""Evaluate the shared extension limit against A, frontend only and B on the development set."""

from __future__ import annotations

import argparse
import csv
import json
import math
import shutil
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor
from functools import partial
from multiprocessing import get_context
from pathlib import Path
from statistics import median

from . import chc_shared_budget as run, chc_prefix_budget_report as previous
from . import chc_layers as bench, chc_baseline as base, chc_report as old, pinned
from .chc_guarded_report import change
from .chc_layers_report import line, solved, delta
from .chc_shared_budget import A,F,B,C,METHODS
from . import chc_native_gap as native, chc_refinement_report as refinement
from .chc_relation_cert_report import RAW, EXTRA, FILES, replay_task, validate_row
from . import chc_shared_stages as probe

HIST = "archived-A"
ALL = HIST,*METHODS
NAMES = {HIST:"上轮 A", A:"A 主对照", F:"F 仅前端", B:"B 前缀预算", C:"C 共享预算"}
TRIALS = 3


def config(folder, prior):
    cfg = json.loads((folder/"settings.json").read_text())
    if set(cfg) != set(METHODS):
        raise ValueError("expected four profiles")
    if (cfg[A]["solver_sha256"] != run.A_SOURCE or cfg[B]["solver_sha256"] != run.B_SOURCE
            or cfg[F]["solver_sha256"] != run.B_SOURCE or cfg[B]["solver_sha256"] != prior[B]["solver_sha256"]):
        raise ValueError("wrong frozen solver")
    shared = dict(prior[A], runner_sha256=base.sha(Path(run.__file__)),
                  workers=cfg[A]["workers"], cpus=cfg[A]["cpus"],
                  python=cfg[A]["python"], system=cfg[A]["system"])
    if not 1 <= shared["workers"] <= shared["cpus"]:
        raise ValueError("invalid parallelism")
    for m in METHODS:
        expected = dict(shared,method=m,solver_sha256=cfg[m]["solver_sha256"],strategy=run.STRATEGY[m])
        if cfg[m] != expected:
            raise ValueError("different strategy, runner, environment or limits")
    return cfg


def rows(ids, method, records):
    checked = refinement.check_rows(ids, method, records)
    for r in checked.values():
        validate_row(dict(r, method=A))
    return checked


def load(root):
    csv.field_size_limit(4 << 20)
    parent = previous.run.ARCHIVE
    if previous.manifest(parent) != (parent/"SHA256SUMS").read_text():
        raise ValueError("changed B archive")
    baseline = previous.load(parent)
    prior,info,history,targets,_,external,labels = baseline
    cfg = config(root,prior)
    records = list(old.read_table(root/"runs.csv",bench.FIELDS))
    order = [(h,m) for h,_,m in run.schedule((h,None) for h in sorted(info))]
    if [(r["sha256"],r["method"]) for r in records] != order:
        raise ValueError("missing, duplicated or reordered rows")
    data = {HIST:history[A]}
    for m in METHODS:
        data[m] = rows(info,m,(r for r in records if r["method"]==m))
    for h in info:
        if old.conflicts({**external[h], **{m:data[m][h] for m in ALL}}, labels[h]):
            raise ValueError("conflicting verdict "+h)
    return cfg, info, data, targets, previous.selected(baseline), external, labels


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
    workers = cfg[A]["workers"]
    with run.packages() as pkgs:
        if run.config(pkgs,workers) != cfg:
            raise ValueError("solver or environment changed after main run")

        def job(item):
            h,m,t = item
            return dict(run.evaluate((h,source[h]),m,pkgs),trial=t)

        with ThreadPoolExecutor(workers) as pool:
            jobs = list(schedule(ids))
            for t in range(1, TRIALS+1):
                print(f"Repeat {t}/{TRIALS}, {len(ids)} inputs x 4 methods",flush=True)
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
    with pinned.package(commit=previous.run.COMMIT,source_sha256=previous.run.SOURCE) as pkg, \
            ProcessPoolExecutor(workers,mp_context=get_context("spawn")) as pool:
        jobs = ((h,b,by_id[h]) for h,b in run.chc26.load_dev() if by_id[h])
        results = list(pool.map(partial(replay_task,package=pkg), jobs))
    n,models = map(sum,zip(*results))
    if n != sum(map(len,by_id.values())):
        raise ValueError("incomplete replay")
    print("Replayed",n,"decisions including",models,"relation models on",previous.run.COMMIT[:7],flush=True)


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
            if m != C:
                for verdict in old.DECISIONS:
                    row[m+"_"+verdict+"_change"] = change(row[m],data[C][h]["status"],verdict)
        for m in METHODS:
            row[m+"_repeats"] = sum(map(old.decision,pairs[m,h])) if (m,h) in pairs else ""
        yield row


def render(inputs,checks,pairs):
    cfg,info,data,targets,prior,external,_ = inputs
    workers = cfg[A]["workers"]
    ids = selected(inputs)
    measures = {m:old.measure(list(data[m].values())) for m in ALL}

    def wins(m,h):
        return sum(map(old.decision,pairs[m,h]))

    def seconds(m,group,key="elapsed_ms"):
        return sum(float(data[m][h][key]) for h in sorted(group))/1000

    out = ["# CHC-COMP 2026 LIA-Lin 开发集 · 共享额外预算","",
           "[逐程序对照](comparison.csv) · [原始证据](runs.csv) · [稳定性复测](checks.csv) · [阶段计时](stages.csv) · [环境与指纹](settings.json)","",
           f"主对照为冻结 A（`{run.A_COMMIT[:7]}`）。F 在冻结 B（`{run.B_COMMIT[:7]}`）上采用 A 的 `relation-cert` 策略，"
           "B 使用同一份代码的 `prefix-budget`，C 为 `shared-budget`。"
           f"805 个开发输入按摘要排序并轮换四版顺序，共享 {workers} 个并发槽。"
           "每次独立进程，10 秒、1 GiB，启动、导入、搜索和最终核验均计时。未运行最终留出集。",
           "","## 开发集主测","",
           line("版本","证明","检错","解决","解决率","超时","其他未决","外部差集","累计秒","平均 ms","PAR-2 ms"),
           line("---",*(["---:"]*10))]
    for m in ALL:
        t = measures[m]
        c = t["counts"]
        gap = len(native.select_gap(data[m],external))
        out.append(line(NAMES[m],c["PROVED"],c["VIOLATED"],t["solved"],f'{t["solved"]/len(info):.2%}',
                        c["TIMEOUT"],len(info)-t["solved"]-c["TIMEOUT"],gap,
                        f'{t["elapsed"]:.2f}',f'{t["mean"]:.1f}',f'{t["par2"]:.1f}'))
    out += ["","外部差集指归档 Spacer 或 Golem 能证明、本版未证明的程序。累计秒为各任务端到端墙钟之和。PAR-2 对每个未解决程序计 20 秒。",
            "","以程序摘要逐个核对。上轮 A 只用于检查历史结论，耗时优先看同批比较。","",
            line("比较","保留证明","新增证明","丢失证明","保留检错","新增检错","丢失检错","累计秒变化","变化率"),
            line("---",*(["---:"]*8))]
    for x,y in ((A,C),(F,C),(B,C),(A,F),(A,B),(HIST,A),(HIST,C)):
        d = measures[y]["elapsed"]-measures[x]["elapsed"]
        out.append(line(f"{NAMES[x]} → {NAMES[y]}",*(v for s in old.DECISIONS for v in delta(data[x],data[y],s)),
                        f"{d:+.2f}",f'{d/measures[x]["elapsed"]:+.2%}'))
    out += ["","## 五个固定目标","",
            "由[早先的证书诊断](../reserve-gap/RESULTS.md)确定，执行时只提供原程序。显示主测获证秒数或未获证的状态，复测栏为三次额外运行的获证次数。","",
            line("程序",*(m+" 主测" for m in "AFBC"),*(m+" 复测" for m in "AFBC")),line("---",*(["---:"]*8))]
    for h in sorted(targets,key=lambda h:info[h]["input"]):
        out.append(line("`"+info[h]["input"]+"`",
                        *(f'{seconds(m,[h]):.3f}' if data[m][h]["status"]=="PROVED" else data[m][h]["status"] for m in METHODS),
                        *(f'{sum(r["status"]=="PROVED" for r in pairs[m,h])}/{TRIALS}' for m in METHODS)))
    out += ["","## 按程序结构比较","",
            line("结构","项数",*(m+" 证明" for m in "AFBC"),*(m+" 检错" for m in "AFBC")),
            line("---",*(["---:"]*9))]
    for shape,name in (("multi","多关系"),("mixed","单关系布尔混合"),("integer","单关系纯整数")):
        group = {h for h,r in info.items() if r["shape"]==shape}
        out.append(line(name,len(group),*(len(group & solved(data[m],s)) for s in old.DECISIONS for m in METHODS)))
    common = set.intersection(*(solved(data[m]) for m in METHODS))
    out += ["","## 四版共同解决的程序","",
            f"固定同批四版均有结论的 {len(common)} 项。导入含 CHC 等价性检查，ICE 统计不含交错探测。P90 取向上取整的第 90 百分位。"
            "查询计数来自求解器，不含离线重放。","",
            line("版本","总秒","中位 ms","P90 ms","导入秒","扣除导入后秒","ICE 秒","查询数","轮数"),
            line("---",*(["---:"]*8))]
    for m in METHODS:
        ts = sorted(float(data[m][h]["elapsed_ms"]) for h in common)
        all_sec = seconds(m,common)
        front = seconds(m,common,"import_ms")
        out.append(line(NAMES[m],f"{all_sec:.2f}",f"{median(ts):.1f}",f"{ts[math.ceil(.9*len(ts))-1]:.1f}",
                        f"{front:.2f}",f"{all_sec-front:.2f}",f'{seconds(m,common,"ice_ms"):.2f}',
                        *(sum(int(data[m][h][k]) for h in common) for k in ("queries","rounds"))))
    out += ["","固定按 A 得出结论的阶段分组，表中为四版在对应组的累计墙钟秒数。","",
            line("A 阶段","程序数","A 秒","F 秒","B 秒","C 秒","C − A 秒"),line("---",*(["---:"]*6))]
    for phase in sorted({data[A][h]["phase"] for h in common}):
        group = {h for h in common if data[A][h]["phase"]==phase}
        out.append(line(phase,len(group),*(f"{seconds(m,group):.2f}" for m in METHODS),
                        f"{seconds(C,group)-seconds(A,group):+.2f}"))
    out += ["","## 稳定性","",
            f"预先纳入[上一轮](../prefix-budget/RESULTS.md)全部 {len(prior)} 个复测程序，再加入四版和历史 A 判定有差异的输入，"
            f"共 {len(ids)} 项。每种方法每个输入另跑 {TRIALS} 次，共用 {workers} 个槽，保持单项限额，轮换提交次序。"
            "复测不回填主测。选中的输入更容易波动，成功率不能外推为整个开发集的解决率。",
            "",line("范围","版本","项数","三次成功","时成时败","全部未决","成功次数"),
            line("---","---",*(["---:"]*5))]
    for name,group in (("全部复测",ids),("原固定子集",prior),("目标",targets),("除目标外",ids-targets)):
        for m in METHODS:
            w = [wins(m,h) for h in group]
            out.append(line(name,NAMES[m],len(group),w.count(TRIALS),sum(0<v<TRIALS for v in w),w.count(0),
                            f"{sum(w)}/{len(group)*TRIALS}"))
    paired = {h for h in ids if all(wins(m,h)==TRIALS for m in METHODS)}
    if paired:
        out += ["",f"四版三轮均解决的 {len(paired)} 项用于比较耗时波动。先对每个程序计算三轮最大耗时减最小耗时，"
                "再对这些极差求中位数和 P90。相对极差以各程序的三轮耗时中位数为分母。",
                "",line("版本","各项中位耗时之和（秒）","极差中位 ms","极差 P90 ms","相对极差中位数"),
                line("---","---:","---:","---:","---:")]
        for m in METHODS:
            samples = [[float(r["elapsed_ms"]) for r in pairs[m,h]] for h in sorted(paired)]
            spans = [max(ts)-min(ts) for ts in samples]
            middle = [median(ts) for ts in samples]
            out.append(line(NAMES[m],f"{sum(middle)/1000:.2f}",f"{median(spans):.1f}",
                            f"{sorted(spans)[math.ceil(.9*len(spans))-1]:.1f}",
                            f"{median(t/mid for t,mid in zip(spans,middle)):.2%}"))
    out += ["","### 复测明细","",
            "状态按上轮 A、本轮 A、F、B、C 的顺序排列。复测栏为额外运行的成功次数。","",
            line("程序",*(NAMES[m] for m in ALL),*(m+" 复测" for m in "AFBC")),
            line("---",*(["---"]*5),*(["---:"]*4))]
    for h in sorted(ids,key=lambda h:info[h]["input"]):
        out.append(line("`"+info[h]["input"]+"`",*(data[m][h]["status"] for m in ALL),
                        *(f"{wins(m,h)}/{TRIALS}" for m in METHODS)))
    decisions = sum(len(solved(data[m])) for m in METHODS)+sum(map(old.decision,checks))
    out += ["",f"主测与复测共 {decisions} 份确定结论经冻结 E 前端独立核验。"
            "逐关系模型直接在原始 Horn 规则上代入，普通证书和具体错误路径使用 E 重放。未发现相反判定。"]
    return "\n".join(out)+"\n"


def check_account(row):
    if row["profile"] != C:
        if row["limit_ms"] or row["remaining_ms"] or any(row[p+"_spent_ms"] or row[p+"_granted_ms"] for p in probe.PHASES):
            raise ValueError("shared account on a control")
        return
    if not row["limit_ms"] and row["status"] == "TIMEOUT":
        return
    limit,remaining = float(row["limit_ms"]),float(row["remaining_ms"])
    if not 0 <= remaining <= limit <= 2500:
        raise ValueError("invalid shared limit")
    spent = 0.
    for p in probe.PHASES:
        granted,used = float(row[p+"_granted_ms"]),float(row[p+"_spent_ms"])
        if not 0 <= used <= granted <= limit-spent+.005:
            raise ValueError("invalid transfer "+p)
        spent += used
    if abs(remaining+spent-limit) > .005:
        raise ValueError("unbalanced account")
    if float(row["retry_granted_ms"]) and (str(row["prefix_complete"])!="1" or float(row["prefix_ms"])>=350):
        raise ValueError("retry without a cheap, complete prefix")


def stage_report(inputs,stages):
    cfg,info,data,_,prior,external,labels = inputs
    ids = selected(inputs)
    if [(r["sha256"],r["profile"]) for r in stages] != list(probe.schedule(ids)):
        raise ValueError("missing or reordered stage measurements")
    rows = {m:{} for m in METHODS}
    for r in stages:
        h = r["sha256"]
        if r["input"]!=info[h]["input"] or r["status"] not in ("PROVED","VIOLATED","UNKNOWN","TIMEOUT"):
            raise ValueError("invalid diagnostic record")
        check_account(r)
        rows[r["profile"]][h] = r
    for h in ids:
        votes = dict(external[h],main=data[A][h],**{m:rows[m][h] for m in METHODS})
        if old.conflicts(votes,labels[h]):
            raise ValueError("diagnostic conflict "+h)
    common = prior & set.intersection(*(solved(rows[m]) for m in METHODS))
    observed = {h for h in prior if all(rows[m][h]["prefix_ms"] and rows[m][h]["import_ms"] for m in METHODS)}
    out = ["","## 分阶段诊断","",
           f"对复测的 {len(ids)} 个程序各额外运行四版一次，下表只汇总预先固定的 {len(prior)} 项，仍用 {cfg[A]['workers']} 个并发槽、10 秒、1 GiB。"
           "诊断采样本身有开销，仅用于解释，不并入主测和稳定性复测。"
           f"第一张表仅取均有导入和前缀记录的 {len(observed)} 项。前缀耗时包含具体反例核验。","",
           line("版本","导入秒","早期 BMC 秒","完整排除前缀","前缀超 500 ms","早期查询总数"),
           line("---",*(["---:"]*5))]
    for m in METHODS:
        group = [rows[m][h] for h in sorted(observed)]
        out.append(line(NAMES[m],*(f"{sum(float(r[k]) for r in group)/1000:.2f}" for k in ("import_ms","prefix_ms")),
                        sum(r["prefix_complete"]=="1" for r in group),sum(float(r["prefix_ms"])>500 for r in group),
                        sum(int(r["prefix_queries"]) for r in group)))
    out += ["",f"仅比较四版都完成的 {len(common)} 项，全部探测包括早期 BMC。","",
            line("版本","导入秒","全部探测秒","ICE 秒","末段搜错秒","原规则核验秒"),line("---",*(["---:"]*5))]
    for m in METHODS:
        out.append(line(NAMES[m],*(f"{sum(float(rows[m][h][k]) for h in sorted(common))/1000:.2f}"
                        for k in ("import_ms","probe_ms","ice_ms","completion_ms","check_ms"))))
    out += ["","### C 的额外预算结算","",
            "按诊断中 C 输出的最后一次完整结算记录统计。仅累计超过原切片的已结算时间，未用完的额度可再次分配。"
            "进程硬超时时正在执行的未结算阶段可能缺失。BMC 行包含候选错误路径重放。","",
            line("阶段","获额程序","实际使用程序","获批秒","已使用秒","退回秒"),line("---",*(["---:"]*5))]
    for p,name in zip(probe.PHASES,("早期 BMC","ICE 重试","多关系位置搜索","布尔上下文")):
        grant,spent = [[float(rows[C][h][p+"_"+k] or 0) for h in sorted(prior)] for k in ("granted_ms","spent_ms")]
        out.append(line(name,sum(v>0 for v in grant),sum(v>0 for v in spent),
                        *(f"{v/1000:.3f}" for v in (sum(grant),sum(spent),sum(grant)-sum(spent)))))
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
    fingerprint = raw+base.sha(Path(probe.__file__))+base.sha(Path(previous.probe.__file__))
    if trace.exists() and saved.exists():
        if saved.read_text()!=fingerprint+base.sha(trace):
            raise ValueError("changed stage measurements")
    else:
        print("Collecting paired frontend and scheduling diagnostics",flush=True)
        trace.write_text(old.csv_text(probe.FIELDS,probe.diagnostic(inputs,selected(inputs))),encoding="utf-8")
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
    print(f"Verified 805 four-way comparisons and {len(checks)} supplemental checks")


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
