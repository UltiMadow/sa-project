"""Check paired A/D experiments, replay original rules, and report stability."""

from __future__ import annotations

import argparse
from collections import Counter, defaultdict
from concurrent.futures import ProcessPoolExecutor
from functools import partial
import json
import math
from multiprocessing import get_context
from pathlib import Path
import shutil
from statistics import median

from . import chc_elastic as run, chc_report as old, chc_baseline as base, pinned
from . import chc_shared_budget_report as previous, chc_elastic_slots as slots
from .chc_elastic import A, D, METHODS
from .chc_layers_report import line, solved, delta
from .chc_refinement_report import stage
from .chc_relation_cert_report import replay_task
from .chc_search_report import population

RAW = ("settings.json","runs.csv","checks.csv","extra.csv","slots.csv")
GENERATED = ("comparison.csv","stability.csv","RESULTS.md")
HIST = "prior-A"
NAMES = {A:"冻结 A", D:"弹性精化 D", HIST:"上轮 A"}


def settings(cfg, current=False):
    cpus = cfg["cpus"]
    if not cpus or len(cpus) != len(set(cpus)) or any(type(n) != int or n < 0 for n in cpus):
        raise ValueError("invalid CPU affinity")
    if (cfg["trials"] != run.TRIALS or cfg["extra"] != run.EXTRA or cfg["frozen"] != run.A_COMMIT
            or cfg["order"] != "same-cpu-alternating" or cfg["prior"] != base.sha(run.PRIOR/"comparison.csv")
            or cfg["runner"] != base.sha(Path(run.__file__)) or cfg["worker"] != base.sha(run.WORKER)):
        raise ValueError("invalid schedule or runner")
    options = cfg["methods"]
    if set(options) != set(METHODS) or options[A]["solver_sha256"] != run.A_SOURCE:
        raise ValueError("wrong control")
    if current and options[D]["solver_sha256"] != pinned.fingerprint(run.bench.ROOT/"loopinv"):
        raise ValueError("solver changed after experiment")
    for m in METHODS:
        expected = dict(options[A], method=m, solver_sha256=options[m]["solver_sha256"],
                        workers=len(cpus), timeout_ms=base.LIMIT_MS, address_space=base.LIMIT_AS,
                        dev_sha256=run.chc26.PARTITIONS["dev"],upstream=run.chc26.src.REVISION,
                        timer_sha256=base.sha(Path(base.__file__)), worker_sha256=base.sha(Path(run.bench.__file__)),
                        runner_sha256=base.sha(Path(run.chc_portfolio.__file__)))
        if options[m] != expected or len(cpus)>options[m]["cpus"]:
            raise ValueError("non-comparable methods")
    return cpus


def validate_pairs(rows, ids, trials, cpus):
    expected = [(h,t,m) for t in trials for h,_,methods in run.order(ids,t) for m in methods]
    if [(r["sha256"],int(r["trial"]),r["method"]) for r in rows] != expected:
        raise ValueError("missing, duplicated or reordered runs")
    for a,b in zip(rows[::2],rows[1::2],strict=True):
        if a["cpu"] != b["cpu"] or int(a["cpu"]) not in cpus:
            raise ValueError("pair assigned to different or unknown CPUs")
    for r in rows:
        if not math.isfinite(float(r["cpu_ms"])) or float(r["cpu_ms"]) < 0:
            raise ValueError("invalid process CPU time")
        details = json.loads(r["details"] or "{}")
        if not isinstance(details,dict) or set(details)-{"location_stats","pair_stats"}:
            raise ValueError("invalid stage data")
        location = details.get("location_stats",{})
        context = details.get("pair_stats",{}).get("contexts",{})
        for stats, key in ((location,"mask_rounds"),(context,"rounds")):
            blocks = stats.get("block_rounds",0)
            if (blocks not in range(0,129,32) or (blocks and r["method"] == A)
                    or stats.get(key,0) > 384+blocks):
                raise ValueError("invalid continuation")
    for m in METHODS:
        for t in trials:
            previous.rows(ids,m,(r for r in rows if r["method"]==m and int(r["trial"])==t))


def load(folder, current=False):
    cfg = json.loads((folder/"settings.json").read_text())
    cpus = settings(cfg,current)
    info = population()
    prior,focus = run.history()
    if set(info) != set(prior):
        raise ValueError("development cohort mismatch")
    main,checks,extra = [list(old.read_table(folder/k, run.FIELDS)) for k in RAW[1:4]]
    validate_pairs(main,info,[0],cpus)
    other = run.changes(prior,focus,main)
    validate_pairs(checks,focus,range(1,run.TRIALS+1),cpus)
    validate_pairs(extra,other,range(1,run.EXTRA+1),cpus)
    data = {m:{r["sha256"]:r for r in main if r["method"] == m} for m in METHODS}
    data[HIST] = {h:dict(status=r[A]) for h,r in info.items()}
    repeats = defaultdict(list)
    for r in checks+extra:
        repeats[r["method"],r["sha256"]].append(r)
    for h,r in info.items():
        votes = [data[m][h] for m in data]
        votes += [dict(status=r[m]) for m in ("spacer","golem","ice-dt")]
        votes += [v for m in METHODS for v in repeats.get((m,h),[])]
        if old.conflicts(dict(enumerate(votes)),r["label"]):
            raise ValueError("verdict conflict "+h)
    return cfg,info,data,focus,repeats


def replay(inputs, workers, diagnostic):
    _,info,data,_,repeats = inputs
    by_id = {}
    for h in info:
        runs = [r for m in METHODS for r in (data[m][h],*repeats.get((m,h),()))]
        by_id[h] = [r for r in runs if old.decision(r)]
    for r in diagnostic:
        if old.decision(r):
            by_id[r["sha256"]].append(r)
    with (pinned.package(commit=run.A_COMMIT,source_sha256=run.A_SOURCE) as pkg,
          ProcessPoolExecutor(workers, mp_context=get_context("spawn")) as pool):
        jobs = ((h,raw,by_id[h]) for h,raw in run.chc26.load_dev() if by_id[h])
        results = list(pool.map(partial(replay_task,package=pkg),jobs))
    n,models = map(sum,zip(*results))
    if n != sum(map(len,by_id.values())):
        raise ValueError("missing replays")
    print(f"Replayed {n} decisions including {models} relation models on {run.A_COMMIT[:7]}")


def aggregate(rows,key):
    return sum(float(r[key]) for r in rows)


def comparison(inputs):
    _,info,data,focus,repeats = inputs
    for h,r in sorted(info.items()):
        line = {k:r[k] for k in ("sha256","input","family","group","shape","label")}
        line.update(focus=int(h in focus),prior_A=r[A])
        for m in METHODS:
            v = data[m][h]
            line[m] = v["status"]
            line[m+"_stage"] = stage(v)
            for key in ("cpu","elapsed_ms","cpu_ms","import_ms","ice_ms","rounds","queries"):
                line[m+"_"+key] = v[key]
            line[m+"_repeat_solved"] = sum(map(old.decision,repeats[m,h])) if (m,h) in repeats else ""
        line["repeats"] = len(repeats.get((A,h),[]))
        for s in old.DECISIONS:
            line[s+"_change"] = previous.change(line[A],line[D],s)
        yield line


def summary(group):
    if not group:
        raise ValueError("empty repeated cohort")
    wins = sum(map(old.decision,group))
    values = [float(v["elapsed_ms"]) for v in group]
    return dict(solved=wins, mean_cpu_ms=round(aggregate(group,"cpu_ms")/len(group),3),
                min_ms=min(values), max_ms=max(values), proved=sum(v["status"]=="PROVED" for v in group),
                violated=sum(v["status"]=="VIOLATED" for v in group),
                median_ms=round(median(values),3), mean_ms=round(sum(values)/len(group),3),
                all_solved=int(wins==len(group)), mixed=int(0<wins<len(group)))


def stability(inputs):
    _,info,data,focus,repeats = inputs
    for h in sorted({h for _,h in repeats}, key=lambda h:(h not in focus,info[h]["input"])):
        row = dict(sha256=h,input=info[h]["input"],family=info[h]["family"],focus=int(h in focus),
                   trials=len(repeats[A,h]))
        for m in METHODS:
            group = repeats[m,h]
            row[m+"_direct_over_384"] = sum(continuation(v)>0 for v in group if v["status"]=="PROVED")
            row[m+"_main"] = data[m][h]["status"]
            row.update({m+"_"+k:v for k,v in summary(repeats[m,h]).items()})
        pairs = [(old.decision(a),old.decision(b)) for a,b in zip(repeats[A,h],repeats[D,h],strict=True)]
        row["D_only"] = pairs.count((False,True))
        row["A_only"] = pairs.count((True,False))
        row["both"] = pairs.count((True,True))
        row["neither"] = pairs.count((False,False))
        yield row


def continuation(row):
    details = json.loads(row["details"] or "{}")
    for key, stats in (("mask_rounds",details.get("location_stats",{})),
                       ("rounds",details.get("pair_stats",{}).get("contexts",{}))):
        if stats.get("stop") == "proved" and stats.get(key,0)>384:
            return stats[key]
    return 0


def render(inputs, stable):
    cfg, info, data, focus, repeats = inputs
    n = len(info)
    common = solved(data[A]) & solved(data[D])
    p = [v for v in stable if v["focus"]]
    measures = {m:old.measure(list(data[m].values())) for m in METHODS}

    def total(m, key, group=info):
        return aggregate([data[m][h] for h in sorted(group)],key)

    def elapsed(m,h):
        r = data[m][h]
        return f'{float(r["elapsed_ms"])/1000:.3f}' if old.decision(r) else r["status"]

    out = ["# CHC-COMP 2026 LIA-Lin 开发集 · 弹性精化","",
           "[逐程序对照](comparison.csv) · [重复统计](stability.csv) · [主测](runs.csv) · [重点复测](checks.csv) · [其他变化项](extra.csv) · [运行环境](settings.json)","",
           f"冻结 A 使用 `{run.A_COMMIT[:7]}` 的 `{A}`。D 使用 `{D}`，保留当前前端，沿用 A 的早期探测和重试。"
           f"每次独立进程，10 秒墙钟、1 GiB 地址空间。{len(cfg['cpus'])} 个并发槽分别绑定逻辑 CPU。"
           "同一输入的两版在同一槽上依次运行。按输入摘要排序，交替先后顺序，下一次复测反转顺序。未运行最终留出集。","",
           "## 主测","","每个开发输入每版运行一次。复测单独统计，不替换主测判定。","",
           line("版本","证明","检错","解决","解决率","超时","其他未决","累计墙钟 s","累计 CPU s","平均 ms","PAR-2 ms"),
           line("---",*(["---:"]*10))]
    for m in METHODS:
        t = measures[m]
        c = t["counts"]
        out.append(line(NAMES[m],c["PROVED"],c["VIOLATED"],t["solved"],f'{t["solved"]/n:.2%}',
                        c["TIMEOUT"],n-t["solved"]-c["TIMEOUT"],f'{t["elapsed"]:.2f}',
                        f'{total(m,"cpu_ms")/1000:.2f}',f'{t["mean"]:.1f}',f'{t["par2"]:.1f}'))
    out += ["","累计墙钟加总各任务的进程启动、导入、求解和最终核验。累计 CPU 为子进程用户态和内核态时间之和。"
            "PAR-2 对未解决项计 20 秒。独立重放另计。","",
            line("比较","保留证明","新增证明","丢失证明","保留检错","新增检错","丢失检错"),
            line("---",*(["---:"]*6))]
    for x,y in ((A,D),(HIST,D),(HIST,A)):
        out.append(line(f"{NAMES[x]} → {NAMES[y]}",*(item for status in old.DECISIONS
                        for item in delta(data[x],data[y],status))))
    out += ["","上轮 A 来自[此前四版主测](../shared-budget/RESULTS.md)，只检查历史判定保留情况。"
            "同批两版的对照包含前端差异，因此时间变化不能完全归因于弹性策略。","",
            "## 开销分解","",
            line("范围","程序数","指标","A","D","D − A","相对变化"),
            line("---","---:","---","---:","---:","---:","---:")]
    for title,group in (("全部",info),("共同解决",common),("共同获证",common & solved(data[A],"PROVED")),
                        ("共同检错",common & solved(data[A],"VIOLATED"))):
        fields = [("elapsed_ms","墙钟 s"),("cpu_ms","CPU s")]
        if title != "全部":
            fields += [("import_ms","导入 s"),("ice_ms","ICE s"),("queries","查询次数"),("rounds","搜索轮数")]
        for key,name in fields:
            a,d = [total(m,key,group)/(1000 if key.endswith("_ms") else 1) for m in METHODS]
            places = 2 if key.endswith("_ms") else 0
            out.append(line(title,len(group),name,f"{a:.{places}f}",f"{d:.{places}f}",f"{d-a:+.{places}f}",
                            f"{(d-a)/a:+.2%}" if a else "—"))
    out += ["","阶段统计只比较共同解决项，超时丢失的内部计数不能按零次处理。查询次数采用求解器的合计字段，"
            "涵盖 ICE、探测和补充搜索，不含导入和独立重放。","",
            "## 七个预选波动程序","",
            f"程序在上次[搜索轨迹分析](../search-traces/RESULTS.md)中选定。每版每项另跑 {run.TRIALS} 次。"
            "主测栏显示获证秒数或未决状态，复测中位数含超时。每次配对仅一方获证的次数单列。","",
            line("程序","A 主测","D 主测","A 复测获证","D 复测获证","仅 A","仅 D","A 中位 s","D 中位 s"),
            line("---",*(["---:"]*8))]
    for row in p:
        h = row["sha256"]
        out.append(line(row["family"],elapsed(A,h),elapsed(D,h),
                        *(f'{row[m+"_proved"]}/{row["trials"]}' for m in METHODS),row["A_only"],row["D_only"],
                        *(f'{row[m+"_median_ms"]/1000:.3f}' for m in METHODS)))
    out += ["",line("版本","获证","全部获证的程序","判定波动的程序","全部超时的程序","累计墙钟 s","累计 CPU s"),
            line("---",*(["---:"]*6))]
    for m in METHODS:
        group = [v for h in sorted(focus) for v in repeats[m,h]]
        out.append(line(NAMES[m],f'{sum(r[m+"_proved"] for r in p)}/{len(group)}',
                        sum(r[m+"_all_solved"] for r in p),sum(r[m+"_mixed"] for r in p),
                        sum(all(v["status"]=="TIMEOUT" for v in repeats[m,h]) for h in focus),
                        f'{aggregate(group,"elapsed_ms")/1000:.2f}',f'{aggregate(group,"cpu_ms")/1000:.2f}'))
    out += ["","波动指同一程序的复测同时出现确定判定和未决。全部超时不能算作稳定获证。"
            "同程序多次运行相关，七个样本的汇总是描述性结果。","",
            "## 主测或历史判定发生变化的程序","",
            line("程序","上轮 A","本轮 A","本轮 D","A 复测解决","D 复测解决","D 主测阶段"),
            line("---",*(["---:"]*6))]
    for row in stable:
        h = row["sha256"]
        if len({data[m][h]["status"] for m in data}) > 1:
            out.append(line(info[h]["input"],info[h][A],*(data[m][h]["status"] for m in METHODS),
                            *(f'{row[m+"_solved"]}/{row["trials"]}' for m in METHODS),stage(data[D][h]) or "—"))
    out += ["",f"除上述 7 项外，只要主测任一版与上轮 A 判定不同，均各追加 {run.EXTRA} 次配对复测。","",
            "## 超过原 384 轮上限后获证的程序","",
            line("D 主测获证","阶段","该阶段轮数","墙钟 s","本轮 A"),
            line("---","---","---:","---:","---")]
    for h,row in sorted(data[D].items()):
        if row["status"]=="PROVED" and continuation(row):
            out.append(line(info[h]["input"],stage(row),continuation(row),elapsed(D,h),data[A][h]["status"]))
    out += ["","只列位置或上下文学习实际执行了第 385 轮且由该阶段直接获证的记录。"
            "这说明该条路径使用了额外轮数，不能据此断言其他轨迹一定需要续跑。"]
    out += ["","## 重点复测的阶段开销","",
            "只统计各自获证的运行。给出直接产生证书的阶段、该阶段轮数的最小值到最大值和局部析取访问行数的中位数。"
            "无局部析取记录时行数留空。阶段的样本集合随超时变化。","",
            line("程序","版本","阶段","获证次数","阶段轮数","超过 384 轮","访问行数中位数"),
            line("---","---","---","---:","---:","---:","---:")]
    for row in p:
        h = row["sha256"]
        for m in METHODS:
            grouped = defaultdict(list)
            for v in repeats[m,h]:
                if v["status"] == "PROVED":
                    grouped[stage(v)].append(v)
            if not grouped:
                out.append(line(row["family"],NAMES[m],"—",0,"—","—","—"))
            for name,group in sorted(grouped.items()):
                rounds,visited = [],[]
                for v in group:
                    details = json.loads(v["details"])
                    loc = details["location_stats"]
                    if v["phase"] == "location":
                        rounds.append(loc.get("mask_rounds") or loc["backward_rounds"])
                        if loc.get("local_rounds"):
                            visited.append(loc["local_rows"])
                    elif name == "contexts":
                        rounds.append(details["pair_stats"]["contexts"]["rounds"])
                span = f'{min(rounds)}–{max(rounds)}' if rounds else "—"
                out.append(line(row["family"],NAMES[m],name,len(group),span,
                                sum(continuation(v)>0 for v in group),median(visited) if visited else "—"))
    out += ["","## 已有覆盖与新方向","",
            "各观察集合可能重叠。独有证明按上轮 A 与已归档三种外部方法的结果确定。"
            "外部未证安全项仅含有安全参考、上轮 A 超时且 Spacer 和 Golem 均未证明的输入。","",
            line("观察项","数量","A 获证","D 获证","D 新增","D 丢失"),line("---",*(["---:"]*5))]
    for title,ids in (
        ("七个波动项",{*focus}),
        ("五个证书目标",{h for h,r in info.items() if r["target"]=="1"}),
        ("上轮 A 独有证明",{h for h,r in info.items() if r[A]=="PROVED" and
                       all(r[k] not in old.DECISIONS for k in ("spacer","golem","ice-dt"))}),
        ("外部未证安全项",{h for h,r in info.items() if r[A]=="TIMEOUT" and old.LABELS[r["label"]]=="PROVED"
                       and "PROVED" not in (r["spacer"],r["golem"])})):
        a,d = [ids & solved(data[m],"PROVED") for m in METHODS]
        out.append(line(title,len(ids),len(a),len(d),len(d-a),len(a-d)))
    return "\n".join(out)+"\n"


def manifest(folder):
    return "".join(f"{base.sha(folder/name)}  {name}\n" for name in RAW+GENERATED)


def analyze(folder, dest, workers):
    if dest is None and manifest(folder) != (folder/"SHA256SUMS").read_text():
        raise ValueError("changed archive")
    inputs = load(folder, current=dest is not None)
    target, = [h for h in inputs[3] if inputs[1][h]["input"].endswith("/NetBSD_loop_int.c_000.smt2")]
    diagnostic = slots.validate(folder,inputs[0],target)
    if workers:
        replay(inputs,workers,diagnostic)
    stable = list(stability(inputs))
    report = [render(inputs,stable),"## NetBSD 单独诊断","",
              "本组在[各槽日志](slots.csv)单列，每个逻辑 CPU 跑两对，交换先后顺序。"
              "增加了阶段记录，未计入主测或十次复测。","",
              line("版本","获证","超时","阶段退出记录"),line("---","---:","---:","---")]
    for m in METHODS:
        group = [r for r in diagnostic if r["method"] == m]
        counts = Counter(r["status"] for r in group)
        stops = Counter(r["context_stop"] or "未记录" for r in group)
        report.append(line(NAMES[m],counts["PROVED"],counts["TIMEOUT"],
                           "，".join(f"{k} × {v}" for k,v in sorted(stops.items()))))
    outputs = {"RESULTS.md":"\n".join(report)+"\n"}
    for name,rows in (("comparison.csv",list(comparison(inputs))),("stability.csv",stable)):
        outputs[name] = old.csv_text(tuple(rows[0]),rows)
    if dest is None:
        if any((folder/k).read_text(encoding="utf-8") != v for k,v in outputs.items()):
            raise ValueError("cannot reproduce report")
    else:
        dest.mkdir(parents=True,exist_ok=True)
        if any(dest.iterdir()):
            raise ValueError("choose a new report directory")
        for name in RAW:
            shutil.copyfile(folder/name,dest/name)
        for name,content in outputs.items():
            (dest/name).write_text(content,encoding="utf-8")
        (dest/"SHA256SUMS").write_text(manifest(dest))
    print("Verified",len(inputs[1]),"pairs,",sum(r["trials"] for r in stable),"additional pairs")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--from-run",type=Path)
    parser.add_argument("--archive",type=Path,default=run.ARCHIVE)
    parser.add_argument("--workers",type=int,default=0,help="positive to replay certificates")
    args = parser.parse_args()
    analyze(args.from_run or args.archive,args.archive if args.from_run else None,args.workers)
