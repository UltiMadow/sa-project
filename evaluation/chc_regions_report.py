"""Audit paired E1/E2 runs and report the independent HOLA/31 experiment."""

import argparse
from collections import defaultdict
from concurrent.futures import ProcessPoolExecutor
from functools import partial
import json
import math
from multiprocessing import get_context
from pathlib import Path
import shutil
from statistics import median

from . import chc_regions as run, chc_hola31 as hola, chc_hola_depth as depth, chc_shared_budget_report as checks
from . import chc_report as old, chc_region_equivalence as encoding
from .chc_cached_report import winning_context
from .chc_elastic_report import aggregate, summary
from .chc_layers_report import line, solved, delta
from .chc_refinement_report import stage
from .chc_relation_cert_report import replay_task
from .chc_search_report import population
from .chc_regions import E1,E2,METHODS,base,netbsd,pairs,pinned

HIST = "previous-E1"
NAMES = {E1:"冻结 E1",E2:"区域缓存 E2",HIST:"上轮 E1"}
RAW = ("settings.json","runs.csv","checks.csv","extra.csv","slots.csv","loaded.csv",
       "hola.json","hola.jsonl","encoding.json","depth.json","depth.jsonl")
OUTPUT = ("comparison.csv","stability.csv","netbsd.csv","hola.csv","RESULTS.md")


def settings(cfg,current):
    cpus,load,opts = cfg["cpus"],cfg["load"],cfg["methods"]
    if set(opts)!=set(METHODS) or opts[E1]["solver_sha256"]!=run.SOURCE:
        raise ValueError("wrong frozen E1")
    for group in (cpus,load):
        if (not group or sorted(set(group))!=group or any(type(i)!=int or i<0 for i in group)
                or len(group)>opts[E1]["cpus"]):
            raise ValueError("invalid CPU list")
    if cfg!=dict(run.metadata(cpus,load),methods=opts):
        raise ValueError("changed runner or schedule")
    if current and opts[E2]["solver_sha256"]!=pinned.fingerprint(pairs.bench.ROOT/"loopinv"):
        raise ValueError("solver changed after snapshot")
    for method in METHODS:
        expected = dict(opts[E1],method=method,solver_sha256=opts[method]["solver_sha256"],
                        timeout_ms=base.LIMIT_MS,address_space=base.LIMIT_AS,workers=len(cpus),
                        dev_sha256=run.chc26.PARTITIONS["dev"],upstream=run.chc26.src.REVISION,
                        timer_sha256=base.sha(Path(base.__file__)),
                        worker_sha256=base.sha(Path(pairs.bench.__file__)),
                        runner_sha256=base.sha(Path(pairs.chc_portfolio.__file__)))
        if opts[method]!=expected:
            raise ValueError("incomparable resources")


def validate(rows,ids,trials,cpus,*,slots=False):
    if slots:
        expected = [(netbsd.TARGET,t,m,c) for batch in run.slot_order(cpus) for c,t,ms in batch for m in ms]
    else:
        expected = [(h,t,m) for h,t,ms in run.order(ids,trials) for m in ms]
    actual = [(r["sha256"],int(r["trial"]),r["method"])+((int(r["cpu"]),) if slots else ()) for r in rows]
    if actual!=expected:
        raise ValueError("wrong trial order or input")
    for a,b in zip(rows[::2],rows[1::2],strict=True):
        if a["cpu"]!=b["cpu"] or int(a["cpu"]) not in cpus:
            raise ValueError("invalid pairing")
    for v in rows:
        if not 0<=float(v["cpu_ms"])<math.inf:
            raise ValueError("invalid CPU time")
        meta = json.loads(v["details"] or "{}")
        if not isinstance(meta,dict) or set(meta)-{"pair_stats","location_stats"}:
            raise ValueError("unexpected solver stats")
        if stage(v)=="contexts":
            ctx = winning_context(v)
            if ctx.get("stop")!="proved" or not 1<=ctx["rounds"]<=512 or v["sha256"]==run.HOLA:
                raise ValueError("incorrect context attribution")
        if slots:
            checks.rows({netbsd.TARGET},v["method"],[v])
    if not slots:
        for t in trials:
            for m in METHODS:
                checks.rows(ids,m,(v for v in rows if v["method"]==m and int(v["trial"])==t))


def validate_hola(cfg,records,*,experiment=hola):
    expected = [(cpu,t,m) for batch in experiment.schedule(cfg["cpus"]) for cpu,t,arms in batch for m in arms]
    if [(r["cpu"],r["trial"],r["arm"]) for r in records]!=expected:
        raise ValueError("invalid HOLA cohort")
    for r in records:
        if (r["sha256"]!=run.HOLA or r["status"] not in ("PROVED","TIMEOUT","UNKNOWN")
                or not 0<r["elapsed_ms"]<=base.LIMIT_MS or not 0<=r["cpu_ms"]<math.inf
                or (r["status"]=="TIMEOUT" and r["elapsed_ms"]!=base.LIMIT_MS)
                or bool(r.get("certificate"))!=(r["status"]=="PROVED")):
            raise ValueError("invalid HOLA result")
        loc = r["location"]
        meta,stats,steps = loc["meta"],loc["stats"],loc["steps"]
        diff = hola.ms(hola.EXTENSION) if r["arm"]=="allowance" else 0
        if (meta["relations"]!=42 or stats["mask_rounds"]!=len(steps)
                or (r["arm"]=="short" and stats["backward_rounds"]>depth.CAP)
                or sum("local" in step for step in steps)!=stats.get("local_rounds",0)
                or any(not ("select" in step or "local" in step) for step in steps)
                or not 0<len(steps)<=512 or not 0<=stats["mask_samples"]<=len(steps)
                or abs(meta["adjusted"]-meta["ceiling"]-diff)>.01
                or meta["adjusted"]>meta["wall_left"]-1000+.1
                or meta["unused"]<-.1):
            raise ValueError("invalid HOLA location budget or path")
        if r["status"]=="PROVED" and (not meta.get("closed") or stats["stop"]!="proved"
                or not meta.get("rule_check") or "external" not in r.get("original",{})):
            raise ValueError("missing location model validation")


def load(folder,current=False):
    cfg = json.loads((folder/"settings.json").read_text())
    settings(cfg,current)
    info = population()
    prior,focus = run.history()
    if info.keys()!=prior.keys() or any(info[h]["input"]!=prior[h]["input"] for h in info):
        raise ValueError("wrong input list")
    main,mixed,extra,regular,loaded = [list(old.read_table(folder/k,pairs.FIELDS)) for k in RAW[1:6]]
    validate(main,info,[0],cfg["cpus"])
    validate(mixed,focus,range(1,pairs.TRIALS+1),cfg["cpus"])
    validate(extra,run.changes(prior,focus,main),range(1,pairs.EXTRA+1),cfg["cpus"])
    for group,key in ((regular,"cpus"),(loaded,"load")):
        validate(group,[netbsd.TARGET],(),cfg[key],slots=True)
    if json.loads((folder/"hola.json").read_text())!=hola.config(cfg["cpus"]):
        raise ValueError("wrong HOLA protocol")
    diag = [json.loads(s) for s in (folder/"hola.jsonl").read_text().splitlines()]
    validate_hola(cfg,diag)
    if json.loads((folder/"depth.json").read_text())!=depth.config(cfg["cpus"]):
        raise ValueError("wrong HOLA backward policy")
    followup = [json.loads(s) for s in (folder/"depth.jsonl").read_text().splitlines()]
    validate_hola(cfg,followup,experiment=depth)
    diag = [dict(r,experiment="budget") for r in diag]+[dict(r,experiment="depth") for r in followup]
    data = {m:{r["sha256"]:r for r in main if r["method"]==m} for m in METHODS}
    data[HIST] = {h:dict(status=r[E1]) for h,r in prior.items()}
    repeats = defaultdict(list)
    for v in mixed+extra:
        repeats[v["method"],v["sha256"]].append(v)
    for h,r in info.items():
        votes = [data[m][h] for m in data]
        votes += [dict(status=r[k]) for k in ("spacer","golem","ice-dt")]
        votes += [v for m in METHODS for v in repeats.get((m,h),())]
        if h==netbsd.TARGET:
            votes += regular+loaded
        if h==run.HOLA:
            votes += diag
        if old.conflicts(dict(enumerate(votes)),r["label"]):
            raise ValueError("conflicting decision "+h)
    return cfg,info,data,focus,repeats,regular,loaded,diag


def replay(inputs,workers):
    _,info,data,_,repeats,regular,loaded,diag = inputs
    found = {h:[r for m in METHODS for r in (data[m][h],*repeats.get((m,h),()))
                if old.decision(r)] for h in info}
    for r in regular+loaded+diag:
        if old.decision(r):
            found[r["sha256"]].append(r)
    with (pinned.package(commit=run.COMMIT,source_sha256=run.SOURCE) as pkg,
          ProcessPoolExecutor(workers,mp_context=get_context("spawn")) as pool):
        jobs = ((h,raw,found[h]) for h,raw in run.chc26.load_dev() if found[h])
        results = list(pool.map(partial(replay_task,package=pkg),jobs))
    n,models = map(sum,zip(*results))
    if n!=sum(map(len,found.values())):
        raise ValueError("missing independent replays")
    print("Replayed",n,"decisions including",models,"relation models on",run.COMMIT[:7],flush=True)


def changes(inputs):
    _,info,data,focus,repeats,*_ = inputs
    for h,r in sorted(info.items()):
        row = {k:r[k] for k in ("sha256","input","family","group","shape","label")}
        row.update(focus=int(h in focus),prior_E1=data[HIST][h]["status"])
        for m in METHODS:
            v = data[m][h]
            row[m] = v["status"]
            row[m+"_stage"] = stage(v)
            for k in ("cpu","elapsed_ms","cpu_ms","import_ms","ice_ms","queries","rounds"):
                row[m+"_"+k] = v[k]
            ctx = winning_context(v)
            row[m+"_context_ms"] = ctx.get("elapsed_ms","")
            row[m+"_context_rounds"] = ctx.get("rounds","")
            row[m+"_repeat_solved"] = sum(map(old.decision,repeats[m,h])) if (m,h) in repeats else ""
        row["repeats"] = len(repeats.get((E1,h),[]))
        for status in old.DECISIONS:
            row[status+"_change"] = checks.change(row[E1],row[E2],status)
        yield row


def paired(a,b):
    votes = [(old.decision(x),old.decision(y)) for x,y in zip(a,b,strict=True)]
    row = dict(trials=len(votes),both=votes.count((True,True)),first_only=votes.count((True,False)),
               second_only=votes.count((False,True)),neither=votes.count((False,False)))
    for m,group in ((E1,a),(E2,b)):
        row.update({m+"_"+k:v for k,v in summary(group).items()})
    return row


def stability(inputs):
    _,info,data,focus,repeats,*_ = inputs
    for h in sorted({h for _,h in repeats},key=lambda h:(h not in focus,info[h]["input"])):
        row = dict(sha256=h,input=info[h]["input"],family=info[h]["family"],focus=int(h in focus))
        row.update({m+"_main":data[m][h]["status"] for m in METHODS})
        row.update(paired(repeats[E1,h],repeats[E2,h]))
        yield row


def netbsd_stats(inputs):
    cfg,_,_,_,repeats,regular,loaded,_ = inputs
    for label,cpus,rows in (("混合",cfg["cpus"],None),("专项",cfg["cpus"],regular),("专项",cfg["load"],loaded)):
        groups = {m:repeats[m,netbsd.TARGET] if rows is None else [r for r in rows if r["method"]==m]
                  for m in METHODS}
        row = dict(group=f"{len(cpus)} 槽{label}",**paired(groups[E1],groups[E2]))
        for m in METHODS:
            winners = [winning_context(r) for r in groups[m] if stage(r)=="contexts"]
            row[m+"_contexts"] = len(winners)
            for k in ("elapsed_ms","rounds"):
                row[m+"_context_"+k] = median(v[k] for v in winners) if winners else ""
        yield row


def hola_row(v):
    loc = v["location"]
    s,a,steps = loc["stats"],loc["meta"],loc["steps"]
    if v["status"]=="PROVED":
        stop = "proved"
    elif "certificate" in a:
        stop = "certificate" if s["stop"]!="proved" else "external"
    else:
        stop = s.get("refinement_stop") or steps[-1].get("interrupted") or s["stop"]
    row = {k:v[k] for k in ("cpu","trial","arm","status","elapsed_ms","cpu_ms")}
    row.update(experiment=v.get("experiment","budget"),stop=stop,reason=s["stop"],
               backward_rounds=s.get("backward_rounds",0),backward_stop=s.get("backward_stop",""),
               cutpoints=s["cutpoints"],columns=s["mask_columns"],rounds=s["mask_rounds"],
               local_rounds=s.get("local_rounds",0),
               samples=s["mask_samples"],grant=s.get("grant_ms",0),location=s["elapsed_ms"],
               external=v.get("original",{}).get("external",""))
    for k in ("compress","backward","setup","training","left","unused","certificate","cert_left",
              "rule_check","cert_end","limit","ceiling","adjusted","wall_left","exit_left","path"):
        row[k] = a.get(k,"")
    for k in ("select","local","teacher","update"):
        row[k] = round(sum(r.get(k,0) for r in steps),4)
    row["selection"] = round(row["select"]+row["local"],4)
    return row


def middle(group,key):
    values = [float(r[key]) for r in group if r[key]!=""]
    return f"{median(values):.2f}" if values else "—"


def hola_section(diag):
    groups = {arm:[v for v in diag if v["arm"]==arm] for arm in hola.ARMS}
    a,b = groups.values()
    names = {"trace":"E1 计时","allowance":"E1 提高续时上限"}
    paired_stats = paired(a,b)
    out = ["## HOLA/31 的独立位置搜索诊断","",
           "[逐次数据](hola.csv) · [逐轮原始记录](hola.jsonl) · [配置](hola.json)","",
           "仅使用冻结 E1 和固定开发样本。两个诊断组采用相同计时探针，"
           "第二组把位置精化允许的最晚截止时间后移 500 ms。仍由原调度器按进展申请续时，"
           "保留至少 1 s 给后续阶段，进程总限时 10 s。该改动只在诊断子进程内生效。"
           "诊断组不参与 E1/E2 的主测、复测或求解率。","",
           line("诊断组","获证","超时","闭合后进入证书","掩码轮数范围","不同样本路径","端到端均值 s","位置阶段中位 ms"),
           line("---",*(["---:"]*7))]
    for arm,g in groups.items():
        s = summary(g)
        rounds = [r["rounds"] for r in g]
        out.append(line(names[arm],f'{s["proved"]}/{len(g)}',sum(r["status"]=="TIMEOUT" for r in g),
                        sum(r["certificate"]!="" for r in g),f'{min(rounds)}–{max(rounds)}',
                        len({r["path"] for r in g}),f'{s["mean_ms"]/1000:.3f}',middle(g,"location")))
    out += ["",f'两组同时获证 {paired_stats["both"]} 对，仅原策略获证 {paired_stats["first_only"]} 对，'
            f'仅提高上限组获证 {paired_stats["second_only"]} 对，同时未决 {paired_stats["neither"]} 对。'
            "路径按精化样本序列的 SHA-256 统计，提前停止会截短序列。","",
            line("组别","停止原因","次数","轮数中位","学习结束余量","未分配续时","进入证书余量","证书结束余量"),
            line("---","---",*(["---:"]*6))]
    for arm,g in groups.items():
        for stop in sorted({r["stop"] for r in g}):
            subset = [r for r in g if r["stop"]==stop]
            out.append(line(names[arm],stop,len(subset),*(middle(subset,k) for k in
                            ("rounds","left","unused","cert_left","cert_end"))))
    out += ["","余量单位为毫秒。未分配续时等于调度允许的最晚截止时间减学习结束时的已分配截止时间。"
            "insufficient time 表示调度器认为预算不足以继续，certificate 表示候选闭合后未能完成内部证书处理。","",
            line("阶段或预算","E1 计时中位 ms","提高上限中位 ms"),line("---","---:","---:")]
    for k,label in (("wall_left","进入位置阶段时的全局剩余"),("limit","位置初始时长"),
                    ("adjusted","位置可用时长上限"),("grant","实际续时"),
                    ("compress","控制流压缩"),("backward","反向推理"),("setup","掩码初始化"),
                    ("training","掩码学习合计"),("selection","其中候选选择，含局部析取"),("teacher","其中反例查询"),
                    ("update","其中样本更新"),("certificate","还原和内部核验"),
                    ("rule_check","其中原图检查"),("external","后续原始规则复核")):
        out.append(line(label,middle(a,k),middle(b,k)))
    out += ["","阶段按一次运行累计后取中位数，未进入的阶段留空。掩码学习包含选择、查询和样本更新。"
            "末尾的两个核验环节分属内部候选检查和工作进程的最终判定，重放另计。"]
    return out


def depth_section(budget,followup):
    out = ["## HOLA/31 反向推理轮数的追加诊断","",
           "上组日志中，反向推理停止的轮次不同，后续获证率也有差异。以下是原日志的分组统计。","",
           line("原诊断组","反向推理进入轮次","获证","掩码轮数中位","选择候选中位 ms"),
           line("---","---:","---:","---:","---:")]
    for arm in hola.ARMS:
        for count in sorted({r["backward_rounds"] for r in budget if r["arm"]==arm}):
            g = [r for r in budget if r["arm"]==arm and r["backward_rounds"]==count]
            out.append(line(arm,count,f'{summary(g)["proved"]}/{len(g)}',middle(g,"rounds"),middle(g,"selection")))
    out += ["","随后另跑[一组配对](depth.jsonl)，对照使用冻结 E1 原策略，实验组仅把反向推理轮数上限从 8 改为 2。"
            "两个诊断组沿用原位置阶段上限、10 秒总限时和相同探针。选择 2 轮源于前一组观察，属于探索性实验。","",
            line("组别","获证","平均耗时 s","反向推理 ms","掩码学习 ms","掩码轮数","选择 ms","反例查询 ms","证书 ms"),
            line("---",*(["---:"]*8))]
    groups = [[r for r in followup if r["arm"]==arm] for arm in depth.ARMS]
    for label,g in zip(("原策略","限制 2 轮"),groups,strict=True):
        stats = summary(g)
        out.append(line(label,f'{stats["proved"]}/{len(g)}',f'{stats["mean_ms"]/1000:.3f}',
                        *(middle(g,k) for k in ("backward","training","rounds","selection","teacher","certificate"))))
    counts = paired(*groups)
    out += ["",f'同时获证 {counts["both"]} 对，仅原策略获证 {counts["first_only"]} 对，'
            f'仅限制轮数组获证 {counts["second_only"]} 对，同时未决 {counts["neither"]} 对。'
            "平均耗时含超时，其余时间和轮数取中位数。修改反向推理轮数也可能改变后续 Z3 搜索路径。"
            "该策略只在这组诊断中启用。"]
    return out


def mask_section(records):
    out = ["## HOLA/31 掩码学习与局部析取","",
           "首轮切换时，同一轮可能先尝试掩码选择，再尝试局部析取。此处统计是否切换过，"
           "候选选择耗时包含两者。进入局部析取的轨迹已经遇到掩码选择困难，两组不能直接用来推断切换的因果效果。","",
           line("诊断","组别","路径","获证","轮数","选择 ms","查询 ms","样本更新 ms"),
           line("---","---","---",*(["---:"]*5))]
    for label,experiment,arms in (("续时","budget",hola.ARMS),("反向轮数","depth",depth.ARMS)):
        for arm in arms:
            for local in (False,True):
                g = [v for v in records if v["experiment"]==experiment and v["arm"]==arm
                     and bool(v["local_rounds"])==local]
                if g:
                    out.append(line(label,arm,"转入局部析取" if local else "仅掩码",
                                    f'{summary(g)["proved"]}/{len(g)}',
                                    *(middle(g,k) for k in ("rounds","selection","teacher","update"))))
    return out


def phase_costs(raw):
    out = ["## HOLA/31 后期的每轮开销","",
           "仅统计续时诊断中的冻结 E1 原策略。每次运行先算区间内每轮均值，再取各次均值的中位数。"
           "选择列包含局部析取。只统计实际走到该区间的运行。","",
           line("轮次","运行数","选择 ms","反例查询 ms","样本更新 ms"),line("---",*(["---:"]*4))]
    traces = [r["location"]["steps"] for r in raw if r["experiment"]=="budget" and r["arm"]=="trace"]
    for lo,hi in ((1,64),(65,128),(129,192),(193,256),(257,320),(321,512)):
        blocks = [steps[lo-1:hi] for steps in traces if len(steps)>=lo]
        if blocks:
            times = []
            for keys in (("select","local"),("teacher",),("update",)):
                values = [sum(v.get(k,0) for v in block for k in keys)/len(block) for block in blocks]
                times.append(f"{median(values):.2f}")
            out.append(line(f"{lo}–{hi}" if hi<512 else "321 起",len(blocks),*times))
    return out


def render(inputs,stable,net,diag,steps):
    cfg,info,data,focus,repeats,_,_,_ = inputs
    common = solved(data[E1]) & solved(data[E2])
    n = len(info)
    out = ["# CHC-COMP 2026 LIA-Lin 开发集 · 区域原子缓存","",
           "[逐程序对照](comparison.csv) · [复测统计](stability.csv) · [NetBSD](netbsd.csv) · "
           "[HOLA/31](hola.csv) · [配置](settings.json) · [主测](runs.csv) · [重点复测](checks.csv) · [变化项](extra.csv)","",
           f"冻结 E1 来自 `{run.COMMIT[:7]}` 的 `{E1}`，E2 使用 `{E2}`。"
           "两版都保留证书缓存，E2 在上下文搜索内额外复用布尔条件和差分约束。"
           f"主测使用 {len(cfg['cpus'])} 个并发槽，每个程序每版单独启动进程，限 10 s 墙钟和 1 GiB 地址空间。"
           "按输入摘要排序，同一次配对使用同一逻辑 CPU，交替先后次序，逐轮反转。只评测开发集。","",
           "## 主测","",
           line("版本","证明","检错","解决","解决率","超时","其他未决","累计墙钟 s","累计 CPU s","平均 ms","PAR-2 ms"),
           line("---",*(["---:"]*10))]
    for m in METHODS:
        rows = list(data[m].values())
        t = old.measure(rows)
        c = t["counts"]
        out.append(line(NAMES[m],c["PROVED"],c["VIOLATED"],t["solved"],f'{t["solved"]/n:.2%}',
                        c["TIMEOUT"],n-t["solved"]-c["TIMEOUT"],f'{t["elapsed"]:.2f}',
                        f'{aggregate(rows,"cpu_ms")/1000:.2f}',f'{t["mean"]:.1f}',f'{t["par2"]:.1f}'))
    out += ["","主测每个输入每版一次，复测单列。墙钟包含进程启动、导入、搜索及原始规则核验，超时计 10 s。"
            "CPU 时间为子进程用户态与内核态之和。PAR-2 对未解决项计 20 s。独立重放另计。","",
            line("比较","保留证明","新增证明","丢失证明","保留检错","新增检错","丢失检错"),line("---",*(["---:"]*6))]
    for x,y in ((E1,E2),(HIST,E2),(HIST,E1)):
        out.append(line(f"{NAMES[x]} → {NAMES[y]}",*(v for status in old.DECISIONS
                        for v in delta(data[x],data[y],status))))
    out += ["","主对照使用同批冻结 E1，另列[上轮 E1](../cached/RESULTS.md)以检查重复运行的波动。","",
            "## 求解开销","",line("范围","程序数","指标","E1","E2","E2 − E1","变化"),
            line("---","---:","---","---:","---:","---:","---:")]
    contexts = {h for h in common if all(stage(data[m][h])=="contexts" for m in METHODS)}
    for title,group in (("全部",info),("共同解决",common),("共同证明",common & solved(data[E1],"PROVED")),
                        ("共同检错",common & solved(data[E1],"VIOLATED")),("共同由上下文获证",contexts)):
        if not group:
            continue
        fields = [("elapsed_ms","墙钟 s"),("cpu_ms","CPU s")]
        if group is not info:
            fields += [("queries","查询次数"),("rounds","搜索轮数")]
        for key,label in fields:
            values = [aggregate([data[m][h] for h in sorted(group)],key) for m in METHODS]
            a,b = (v/1000 if key.endswith("_ms") else v for v in values)
            p = 2 if key.endswith("_ms") else 0
            out.append(line(title,len(group),label,f"{a:.{p}f}",f"{b:.{p}f}",f"{b-a:+.{p}f}",
                            f"{(b-a)/a:+.2%}" if a else "—"))
    if contexts:
        a,b = [sum(winning_context(data[m][h])["elapsed_ms"] for h in sorted(contexts))/1000 for m in METHODS]
        faster = sum(winning_context(data[E2][h])["elapsed_ms"]<winning_context(data[E1][h])["elapsed_ms"]
                     for h in contexts)
        same = sum(data[E1][h]["certificate"]==data[E2][h]["certificate"] for h in contexts)
        out.append(line("共同由上下文获证",len(contexts),"仅上下文 s",f"{a:.2f}",f"{b:.2f}",
                        f"{b-a:+.2f}",f"{b/a-1:+.2%}" if a else "—"))
        out += ["",f"共同由上下文获证的 {len(contexts)} 项中，E2 的上下文阶段在 {faster} 项上更快，"
                f"{same} 项的证书文本完全相同。搜索路径可能变化。"]

    out += ["","查询和轮数只比较共同解决项，超时后缺失的计数不计为零。查询不含导入和独立重放。","",
            "## 七个预选波动程序","",
            line("程序","E1 主测","E2 主测","E1 复测解决","E2 复测解决","仅 E1","仅 E2","E1 中位 s","E2 中位 s"),
            line("---",*(["---:"]*8))]
    for r in stable:
        if r["focus"]:
            out.append(line(r["family"],*(r[m+"_main"] for m in METHODS),
                            *(f'{r[m+"_solved"]}/{r["trials"]}' for m in METHODS),
                            r["first_only"],r["second_only"],*(f'{r[m+"_median_ms"]/1000:.3f}' for m in METHODS)))
    out += ["","## 主测或历史判定发生变化的程序","",
            f"重点程序额外跑 {pairs.TRIALS} 对。其他任一版判定与上轮 E1 不同的程序额外跑 {pairs.EXTRA} 对。"
            "复测不能覆盖主测的丢失。","",
            line("程序","上轮 E1","E1","E2","E1 复测解决","E2 复测解决","E1 主测阶段","E2 主测阶段"),
            line("---","---","---","---","---:","---:","---","---")]
    for r in stable:
        h = r["sha256"]
        if len({data[m][h]["status"] for m in data})>1:
            out.append(line(info[h]["input"],*(data[m][h]["status"] for m in (HIST,E1,E2)),
                            *(f'{r[m+"_solved"]}/{r["trials"]}' for m in METHODS),
                            *(stage(data[m][h]) or "—" for m in METHODS)))
    out += ["","## NetBSD 的成对复测","",
            "混合复测取自七个程序的复测。另两组只运行 NetBSD，见[常规](slots.csv)和[高负载](loaded.csv)。"
            f"每个槽 {run.prior.SLOT_TRIALS} 对，每批同步启动两版，下一轮在同一 CPU 上交换版本。","",
            line("场景","E1 获证","E2 获证","仅 E1","仅 E2","都未决","E1 平均 s","E2 平均 s",
                 "E1 上下文 ms","E2 上下文 ms"),line("---",*(["---:"]*9))]
    for r in net:
        out.append(line(r["group"],*(f'{r[m+"_proved"]}/{r["trials"]}' for m in METHODS),
                        r["first_only"],r["second_only"],r["neither"],
                        *(f'{r[m+"_mean_ms"]/1000:.3f}' for m in METHODS),
                        *(middle([r],m+"_context_elapsed_ms") for m in METHODS)))
    out += ["","均值包含超时。上下文耗时取该阶段直接获证样本的中位数，获证样本构成可能不同。",""]
    basic,cache = [sum(r[key] for r in steps)/1e6 for key in ("plain_ns","cached_ns")]
    out += ["## 同一条 NetBSD 样本路径的公式重放","",
            f"额外从 E2 捕获 [区域更新样本](encoding.json)，在同一版本中开关原子缓存，"
            f"以相同顺序重放 {len(steps)} 轮。每轮均用 Z3 的结构相等检查核对当前态和后继态，"
            f"共 {2*len(steps)} 个公式全部相同。逐轮交换计时顺序，累计构造时间由 {basic:.2f} ms "
            f"变为 {cache:.2f} ms（{cache/basic-1:+.2%}）。只计公式构造，不计归纳查询、证书生成和重放。"
            "该单路径实验不计入求解成绩。",""]
    budget = [r for r in diag if r["experiment"]=="budget"]
    followup = [r for r in diag if r["experiment"]=="depth"]
    out += hola_section(budget)+[""]+depth_section(budget,followup)
    out += [""]+mask_section(diag)+[""]+phase_costs(inputs[-1])
    return "\n".join(out)+"\n"


def manifest(folder):
    return "".join(f"{base.sha(folder/k)}  {k}\n" for k in RAW+OUTPUT)


def analyze(folder,dest=None,workers=0):
    if not dest and manifest(folder)!=(folder/"SHA256SUMS").read_text():
        raise ValueError("archive changed")
    inputs = load(folder,current=dest is not None)
    steps = encoding.validate(json.loads((folder/"encoding.json").read_text()),inputs[0])
    if workers:
        replay(inputs,workers)
    stable = list(stability(inputs))
    net = list(netbsd_stats(inputs))
    diag = list(map(hola_row,inputs[-1]))
    output = {"RESULTS.md":render(inputs,stable,net,diag,steps)}
    for name,rows in (("comparison.csv",list(changes(inputs))),("stability.csv",stable),
                      ("netbsd.csv",net),("hola.csv",diag)):
        output[name] = old.csv_text(tuple(rows[0]),rows)
    if not dest:
        if any((folder/k).read_text(encoding="utf-8")!=v for k,v in output.items()):
            raise ValueError("table mismatch")
    else:
        dest.mkdir(parents=True,exist_ok=True)
        if any(dest.iterdir()):
            raise ValueError("choose a new report directory")
        for name in RAW:
            shutil.copyfile(folder/name,dest/name)
        for name,content in output.items():
            (dest/name).write_text(content,encoding="utf-8")
        (dest/"SHA256SUMS").write_text(manifest(dest))
    print("Verified",len(inputs[1]),"pairs,",sum(r["trials"] for r in stable),"mixed repeats,",
          sum(r["trials"] for r in net[1:]),"NetBSD pairs and",len(diag)//2,"HOLA diagnostic pairs")
    return inputs


if __name__=="__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--from-run",type=Path)
    parser.add_argument("--archive",type=Path,default=run.ARCHIVE)
    parser.add_argument("--workers",type=int,default=0,help="positive to replay every decision")
    args = parser.parse_args()
    analyze(args.from_run or args.archive,args.archive if args.from_run else None,args.workers)
