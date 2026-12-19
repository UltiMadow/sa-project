"""Audit the incremental mask experiment, including independently checked decisions."""

import argparse
from collections import Counter,defaultdict
from concurrent.futures import ProcessPoolExecutor
from functools import partial
import csv
import gzip
import json
import math
from multiprocessing import get_context
from pathlib import Path
import shutil
from statistics import median
from types import SimpleNamespace

from . import chc_incremental as run, chc_mask_study as study, chc_report as old
from . import chc_shared_budget_report as checks
from .chc_incremental import E2,E3,METHODS,HOLA,pairs,base,pinned
from .chc_elastic_report import summary,aggregate
from .chc_layers_report import line,solved,delta
from .chc_refinement_report import stage
from .chc_regions_report import validate_hola,hola_row,middle
from .chc_relation_cert_report import replay_task
from .chc_search_report import population

RAW = ("settings.json","runs.csv","checks.csv","extra.csv","slots.csv","loaded.csv",
       "probe.json","probe.jsonl","history.json.gz","light.csv")
OUTPUT = ("comparison.csv","stability.csv","hola.csv","profile.csv","prefixes.csv","RESULTS.md")
HIST = "prior-E2"
NAMES = {E2:"冻结 E2",E3:"增量选择 E3",HIST:"上轮 E2"}


def settings(cfg,current):
    cpus,load,opts = cfg["cpus"],cfg["load"],cfg["methods"]
    if set(opts)!=set(METHODS) or opts[E2]["solver_sha256"]!=run.SOURCE:
        raise ValueError("wrong E2 snapshot")
    for group in (cpus,load):
        if (not group or sorted(set(group))!=group or any(type(i)!=int or i<0 for i in group)
                or len(group)>opts[E2]["cpus"]):
            raise ValueError("invalid CPU group")
    if cfg!=dict(run.metadata(cpus,load),methods=opts):
        raise ValueError("changed development protocol")
    if current and opts[E3]["solver_sha256"]!=pinned.fingerprint(pairs.bench.ROOT/"loopinv"):
        raise ValueError("solver changed after snapshot")
    for m in METHODS:
        expected = dict(opts[E2],method=m,solver_sha256=opts[m]["solver_sha256"],
                        timeout_ms=base.LIMIT_MS,address_space=base.LIMIT_AS,workers=len(cpus),
                        dev_sha256=run.chc26.PARTITIONS["dev"],upstream=run.chc26.src.REVISION,
                        timer_sha256=base.sha(Path(base.__file__)),
                        worker_sha256=base.sha(Path(pairs.bench.__file__)),
                        runner_sha256=base.sha(Path(pairs.chc_portfolio.__file__)))
        if opts[m]!=expected:
            raise ValueError("incomparable environments")


def validate(rows,ids,trials,cpus,*,slots=False):
    if slots:
        expected = [(HOLA,t,m,c) for batch in run.waves(cpus) for c,t,ms in batch for m in ms]
    else:
        expected = [(h,t,m) for h,t,ms in run.order(ids,trials) for m in ms]
    actual = [(r["sha256"],int(r["trial"]),r["method"])+((int(r["cpu"]),) if slots else ()) for r in rows]
    if actual!=expected:
        raise ValueError("wrong program or trial sequence")
    for a,b in zip(rows[::2],rows[1::2],strict=True):
        if a["cpu"]!=b["cpu"] or int(a["cpu"]) not in cpus:
            raise ValueError("unpaired CPUs")
    for r in rows:
        if not 0<=float(r["cpu_ms"])<math.inf:
            raise ValueError("invalid CPU time")
        meta = json.loads(r["details"] or "{}")
        if not isinstance(meta,dict) or set(meta)-{"pair_stats","location_stats"}:
            raise ValueError("unexpected solver stats")
        loc = meta.get("location_stats",{})
        if "edge_visits" in loc and r["method"]!=E3:
            raise ValueError("incremental counters on E2")
        if slots:
            checks.rows({HOLA},r["method"],[r])
    if not slots:
        for t in trials:
            for m in METHODS:
                checks.rows(ids,m,(r for r in rows if r["method"]==m and int(r["trial"])==t))


def validate_prefixes(trace):
    if trace["input"]!=HOLA or not 0<trace["size"]<=524288:
        raise ValueError("wrong prefix study")
    counts = trace["counts"]
    if (not 0<len(counts)<=512 or list(counts[0])!=[0,0,0]
            or list(counts[-1])!=[len(trace[k]) for k in ("pos","neg","edges")]):
        raise ValueError("invalid mask stream")
    for prev,cur in zip(counts,counts[1:]):
        if sorted(y-x for x,y in zip(prev,cur,strict=True))!=[0,0,1]:
            raise ValueError("masks are not append-only")
    masks = [*trace["pos"],*trace["neg"]]
    for src,dst in trace["edges"]:
        masks.extend((src,dst))
    if any(not 0<=int(v,16)<(1<<trace["size"]) for v in masks):
        raise ValueError("invalid rejection mask")
    # Do not accept an equality flag. Recompute both selectors on every
    # archived prefix and check identity, counts, and work counters.
    for r,reference in zip(trace["rows"],study.compare(trace),strict=True):
        for k in ("full_ns","incremental_ns"):
            if not 0<r[k]<math.inf:
                raise ValueError("invalid selection timing")
            reference[k] = r[k]
        if r!=reference:
            raise ValueError("changed incremental selection or work counters")


def load(folder,current=False):
    csv.field_size_limit(4<<20)
    cfg = json.loads((folder/"settings.json").read_text())
    settings(cfg,current)
    info = population()
    prior,focus = run.history()
    if info.keys()!=prior.keys() or any(info[h]["input"]!=prior[h]["input"] for h in info):
        raise ValueError("wrong development cohort")
    main,mixed,extra,regular,loaded = [list(old.read_table(folder/k,pairs.FIELDS)) for k in RAW[1:6]]
    validate(main,info,[0],cfg["cpus"])
    validate(mixed,focus,range(1,pairs.TRIALS+1),cfg["cpus"])
    validate(extra,run.changes(prior,focus,main),range(1,pairs.EXTRA+1),cfg["cpus"])
    for group,key in ((regular,"cpus"),(loaded,"load")):
        validate(group,[HOLA],(),cfg[key],slots=True)
    light = list(old.read_table(folder/"light.csv",pairs.FIELDS))
    validate(light,[HOLA],(),study.light_cpus(cfg),slots=True)
    if json.loads((folder/"probe.json").read_text())!=study.config(cfg):
        raise ValueError("changed HOLA probe")
    diag = [json.loads(s) for s in (folder/"probe.jsonl").read_text().splitlines()]
    validate_hola(cfg,diag,experiment=SimpleNamespace(schedule=run.waves))
    for r in diag:
        stats = r["location"]["stats"]
        if r["status"]=="PROVED" and (r["arm"]==E3)!=("edge_visits" in stats):
            raise ValueError("wrong selector in timing probe")
    trace = json.loads(gzip.decompress((folder/"history.json.gz").read_bytes()))
    validate_prefixes(trace)
    data = {m:{r["sha256"]:r for r in main if r["method"]==m} for m in METHODS}
    data[HIST] = {h:dict(status=r[E2]) for h,r in prior.items()}
    repeats = defaultdict(list)
    for v in mixed+extra:
        repeats[v["method"],v["sha256"]].append(v)
    for h,r in info.items():
        votes = [data[m][h] for m in data]
        votes += [dict(status=r[k]) for k in ("spacer","golem","ice-dt")]
        votes += [v for m in METHODS for v in repeats.get((m,h),())]
        if h==HOLA:
            votes += regular+loaded+light+diag
        if old.conflicts(dict(enumerate(votes)),r["label"]):
            raise ValueError("conflicting decision "+h)
    return cfg,info,data,focus,repeats,regular,loaded,light,diag,trace


def replay(inputs,workers):
    _,info,data,_,repeats,regular,loaded,light,diag,_ = inputs
    found = {h:[r for m in METHODS for r in (data[m][h],*repeats.get((m,h),()))
                if old.decision(r)] for h in info}
    found[HOLA].extend(r for r in regular+loaded+light+diag if old.decision(r))
    with (pinned.package(commit=run.COMMIT,source_sha256=run.SOURCE) as pkg,
          ProcessPoolExecutor(workers,mp_context=get_context("spawn")) as pool):
        jobs = ((h,raw,found[h]) for h,raw in run.chc26.load_dev() if found[h])
        results = list(pool.map(partial(replay_task,package=pkg),jobs))
    n,models = map(sum,zip(*results))
    if n!=sum(map(len,found.values())):
        raise ValueError("missing replays")
    print("Replayed",n,"decisions including",models,"relation models on",run.COMMIT[:7],flush=True)


def comparison(inputs):
    _,info,data,focus,repeats,*_ = inputs
    for h,r in sorted(info.items()):
        row = {k:r[k] for k in ("sha256","input","family","group","shape","label")}
        row.update(focus=int(h in focus),prior_E2=data[HIST][h]["status"])
        for m in METHODS:
            v = data[m][h]
            row[m] = v["status"]
            row[m+"_stage"] = stage(v)
            for k in ("cpu","elapsed_ms","cpu_ms","import_ms","ice_ms","queries","rounds"):
                row[m+"_"+k] = v[k]
            loc = json.loads(v["details"] or "{}").get("location_stats",{})
            for k in ("elapsed_ms","mask_rounds","mask_columns","local_rounds","edge_visits",
                      "reused_filters","scanned_filters"):
                row[m+"_location_"+k] = loc.get(k,"")
            row[m+"_repeat_solved"] = sum(map(old.decision,repeats[m,h])) if (m,h) in repeats else ""
        row["repeats"] = len(repeats.get((E2,h),[]))
        for status in old.DECISIONS:
            row[status+"_change"] = checks.change(row[E2],row[E3],status)
        yield row


def paired(a,b):
    votes = [(old.decision(x),old.decision(y)) for x,y in zip(a,b,strict=True)]
    row = dict(trials=len(votes),both=votes.count((True,True)),E2_only=votes.count((True,False)),
               E3_only=votes.count((False,True)),neither=votes.count((False,False)))
    for m,group in ((E2,a),(E3,b)):
        row.update({m+"_"+k:v for k,v in summary(group).items()})
    return row


def stability(inputs):
    _,info,data,focus,repeats,*_ = inputs
    for h in sorted({h for _,h in repeats},key=lambda h:(h not in focus,info[h]["input"])):
        row = dict(sha256=h,input=info[h]["input"],family=info[h]["family"],focus=int(h in focus))
        row.update({m+"_main":data[m][h]["status"] for m in METHODS})
        row.update(paired(repeats[E2,h],repeats[E3,h]))
        yield row


def hola_stats(inputs):
    cfg,_,_,_,repeats,regular,loaded,light,diag,_ = inputs
    for label,cpus,rows in (("混合",cfg["cpus"],None),("专项",cfg["cpus"],regular),
                            ("专项",cfg["load"],loaded),("补充专项",study.light_cpus(cfg),light),
                            ("分段计时",cfg["cpus"],diag)):
        groups = {m:repeats[m,HOLA] if rows is None else
                  [r for r in rows if r.get("method",r.get("arm"))==m] for m in METHODS}
        row = dict(group=f"{len(cpus)} 槽{label}",**paired(groups[E2],groups[E3]))
        for m,group in groups.items():
            wins = [v for v in group if v["status"]=="PROVED"]
            row[m+"_success_ms"] = middle(wins,"elapsed_ms") if wins else ""
            row[m+"_timeout"] = sum(v["status"]=="TIMEOUT" for v in group)
        yield row


def probe_row(v):
    row = hola_row(dict(v,experiment="incremental"))
    for k in ("edge_visits","reused_filters","scanned_filters"):
        row[k] = v["location"]["stats"].get(k,"")
    return row


def profile(rows,raw):
    out = ["## HOLA/31 位置学习的分段计时","",
           "[阶段明细](profile.csv) · [逐轮日志](probe.jsonl) · [配置](probe.json)","",
           "另起一批进程，两版使用相同的分段计时探针。维持各自原始搜索、预算和验证流程。"
           "阶段按单次运行累加后取中位数，单位为 ms。未进入的阶段不计入对应中位数。","",
           line("阶段","E2","E3"),line("---","---:","---:")]
    groups = [[v for v in rows if v["arm"]==m] for m in METHODS]
    for k,label in (("backward","反向推理"),("setup","掩码初始化"),("training","学习合计"),
                    ("select","其中掩码选择与解码"),("local","其中局部析取选择"),
                    ("teacher","其中反例查询"),("update","其中样本更新"),("certificate","证书还原与核验"),
                    ("external","后续原始规则核验"),("location","位置阶段合计")):
        out.append(line(label,*(middle(g,k) for g in groups)))
    out += ["","掩码选择与解码包含选择位集、解码和构造候选。局部析取选择列对未切换的运行按 0 计。"
            "首个切换轮次可能调用两个选择器。","",
            line("版本","路径","获证","学习轮数中位","掩码选择中位 ms","局部选择中位 ms","反例查询中位 ms"),
            line("---","---",*(["---:"]*5))]
    for m,g in zip(METHODS,groups,strict=True):
        for local in (False,True):
            subset = [v for v in g if bool(v["local_rounds"])==local]
            if subset:
                out.append(line(NAMES[m],"转入局部析取" if local else "仅掩码",
                                f'{summary(subset)["proved"]}/{len(subset)}',
                                *(middle(subset,k) for k in ("rounds","select","local","teacher"))))
        stops = Counter(v["stop"] for v in g if v["status"]!="PROVED")
        out.append(line(NAMES[m],"未决原因","、".join(f"{k} × {v}" for k,v in sorted(stops.items())) or "无",
                        "—","—","—","—"))
    out += ["","### 每次调用掩码选择器的成本","",
            line("轮次","E2 运行数","E3 运行数","E2 选择 ms","E3 选择 ms"),line("---",*(["---:"]*4))]
    for lo,hi in ((1,64),(65,128),(129,192),(193,256),(257,320),(321,512)):
        costs = {m:[] for m in METHODS}
        for v in raw:
            times = [s["select"] for s in v["location"]["steps"][lo-1:hi] if "select" in s]
            if times:
                costs[v["arm"]].append(sum(times)/len(times))
        if any(costs.values()):
            out.append(line(f"{lo}–{hi}" if hi<512 else "321 起",*(len(costs[m]) for m in METHODS),
                            *(f"{median(costs[m]):.3f}" if costs[m] else "—" for m in METHODS)))
    out += ["","先取每次运行在相应区间内的平均值，再取各次均值的中位数。"
            "只统计实际调用掩码选择器的轮次。后期进入区间的样本集合可能不同。"]
    return out


def render(inputs,stable,hola,diag):
    cfg,info,data,focus,repeats,_,_,_,raw,trace = inputs
    n = len(info)
    common = solved(data[E2]) & solved(data[E3])
    masks = {h for h in common if all(stage(data[m][h]) in ("masks","local-or") for m in METHODS)}
    out = ["# CHC-COMP 2026 LIA-Lin 开发集 · 增量位置掩码选择","",
           "[逐项判定](comparison.csv) · [稳定性](stability.csv) · [HOLA/31](hola.csv) · [配置](settings.json) · "
           "[主测](runs.csv) · [重点复测](checks.csv) · [其他变化项](extra.csv)","",
           f"对照 E2 取自 `{run.COMMIT[:7]}` 的 `{E2}`。E3 为 `{E3}`。主测使用 {len(cfg['cpus'])} 个槽。"
           "同一程序两版各启动独立进程，限 10 秒墙钟、1 GiB 地址空间，固定在相同逻辑 CPU 上。"
           "按输入摘要排序，交替先后顺序，复测按轮次反转。只跑开发集。","",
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
    for x,y in ((E2,E3),(HIST,E3),(HIST,E2)):
        out.append(line(f"{NAMES[x]} → {NAMES[y]}",*(v for status in old.DECISIONS
                        for v in delta(data[x],data[y],status))))
    out += ["","主对照为同批冻结 E2，另列[上轮 E2](../regions/RESULTS.md)以检查重复运行的波动。","",
            "## 求解开销","",line("范围","程序数","指标","E2","E3","E3 − E2","变化"),
            line("---","---:","---","---:","---:","---:","---:")]
    for title,group in (("全部",info),("共同解决",common),("共同证明",common & solved(data[E2],"PROVED")),
                        ("共同检错",common & solved(data[E2],"VIOLATED")),("共同经掩码或局部析取获证",masks)):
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
    if masks:
        loc = {m:{h:json.loads(data[m][h]["details"])["location_stats"]["elapsed_ms"]
                  for h in sorted(masks)} for m in METHODS}
        a,b = (sum(loc[m].values())/1000 for m in METHODS)
        out.append(line("共同经掩码或局部析取获证",len(masks),"仅位置阶段 s",f"{a:.2f}",f"{b:.2f}",
                        f"{b-a:+.2f}",f"{b/a-1:+.2%}" if a else "—"))
        faster = sum(loc[E3][h]<loc[E2][h] for h in masks)
        out += ["",f"两版均经掩码或局部析取获证的 {len(masks)} 项中，E3 的位置阶段在 {faster} 项上更快。"]
    out += ["","只有共同解决项可比较实际查询和轮数。查询不含导入与独立重放。"]
    switches = [h for h in sorted(common) if stage(data[E2][h])!=stage(data[E3][h])]
    if switches:
        out += ["","### 相同结论但获证或检错阶段不同","",
                line("程序","E2 阶段","E3 阶段","E2 墙钟 ms","E3 墙钟 ms"),
                line("---","---","---","---:","---:")]
        for h in switches:
            out.append(line(info[h]["input"],*(stage(data[m][h]) for m in METHODS),
                            *(data[m][h]["elapsed_ms"] for m in METHODS)))
    out += ["","## 七个预选波动程序","",
            line("程序","E2 主测","E3 主测","E2 复测解决","E3 复测解决","仅 E2","仅 E3","E2 中位 s","E3 中位 s"),
            line("---",*(["---:"]*8))]
    for r in stable:
        if r["focus"]:
            out.append(line(r["family"],*(r[m+"_main"] for m in METHODS),
                            *(f'{r[m+"_solved"]}/{r["trials"]}' for m in METHODS),
                            r["E2_only"],r["E3_only"],*(f'{r[m+"_median_ms"]/1000:.3f}' for m in METHODS)))
    out += ["","## 主测或历史判定发生变化的程序","",
            f"重点程序额外跑 {pairs.TRIALS} 对。其他任一版判定与上轮 E2 不同的程序额外跑 {pairs.EXTRA} 对。"
            "复测不覆盖主测的丢失。","",
            line("程序","上轮 E2","E2","E3","E2 复测解决","E3 复测解决","E2 主测阶段","E3 主测阶段"),
            line("---","---","---","---","---:","---:","---","---")]
    for r in stable:
        h = r["sha256"]
        if len({data[m][h]["status"] for m in data})>1:
            out.append(line(info[h]["input"],*(data[m][h]["status"] for m in (HIST,E2,E3)),
                            *(f'{r[m+"_solved"]}/{r["trials"]}' for m in METHODS),
                            *(stage(data[m][h]) or "—" for m in METHODS)))
    out += ["","## HOLA/31 配对复测","",
            "[普通负载](slots.csv) · [高负载](loaded.csv) · [低负载补充](light.csv) · [统计](hola.csv)","",
            "混合复测与其他重点程序共享工作进程。专项每轮在指定槽位同时跑同一程序，第二批对调版本。"
            "混合复测后增加低负载一组，隔一个槽取一个 CPU。分段计时单列。各行独立统计，超时按 10 s 计入均值和中位数。","",
            line("组","E2 获证","E3 获证","双方获证","仅 E2","仅 E3","双方未决",
                 "E2 平均 s","E3 平均 s","E2 中位 s","E3 中位 s","E2 成功中位 s","E3 成功中位 s"),
            line("---",*(["---:"]*12))]
    for row in hola:
        out.append(line(row["group"],*(f'{row[m+"_proved"]}/{row["trials"]}' for m in METHODS),
                        *(row[k] for k in ("both","E2_only","E3_only","neither")),
                        *(f'{float(row[m+"_"+k])/1000:.3f}' if row[m+"_"+k]!="" else "—"
                          for k in ("mean_ms","median_ms","success_ms") for m in METHODS)))
    out += ["","同槽配对控制 CPU 的差异。不同进程的约束查询可能给出不同反例，"
            "部分运行还会转入局部析取。成功样本的中位数受成功集合变化影响。",""]
    out += [line("组","E2 平均 CPU s","E3 平均 CPU s","E3 平均墙钟变化"),
            line("---","---:","---:","---:")]
    for row in hola:
        out.append(line(row["group"],*(f'{row[m+"_mean_cpu_ms"]/1000:.3f}' for m in METHODS),
                        f'{row[E3+"_mean_ms"]/row[E2+"_mean_ms"]-1:+.2%}'))
    out += ["","### 各批次获证次数","",
            "每个单元格为该批 E2 / E3 的获证次数。每版每批运行次数等于槽数，"
            "同批内有两种先后顺序。批次间的负载和搜索路径都可能变化。","",
            line("组",*(f"第 {i} 批" for i in range(1,run.TRIALS+1))),
            line("---",*(["---:"]*run.TRIALS))]
    for stats,group in zip(hola[1:],inputs[5:9],strict=True):
        cells = []
        for t in range(1,run.TRIALS+1):
            cells.append(" / ".join(str(sum(int(r["trial"])==t and r.get("method",r.get("arm"))==m
                                            and r["status"]=="PROVED" for r in group)) for m in METHODS))
        out.append(line(stats["group"],*cells))
    out += [""]+profile(diag,raw)
    steps = trace["rows"]
    last = steps[-1]
    a,b = (sum(r[k] for r in steps)/1e6 for k in ("full_ns","incremental_ns"))
    total = last["reused"]+last["scanned"]
    out += ["","## 同一反例历史上的选择开销","",
            "[逐轮统计](prefixes.csv) · [掩码及选中位集](history.json.gz)","",
            f"额外采集一条 HOLA/31 的 E3 学习历史，共 {trace['size']} 列。对每个前缀分别执行 E2 "
            "的全量算法和 E3 的增量算法，交替先后顺序。逐轮核对可行位集和最终选择，"
            "包括无解或触发回退。仅计位集选择，不含解码、公式构造、Z3、局部析取或证书核验。","",
            line("匹配轮数","末轮正例","末轮负例","末轮蕴含","E2 合计 ms","E3 合计 ms","耗时变化","倍速"),
            line("---:",*(["---:"]*7)),
            line(f"{len(steps)}/{len(steps)}",last["positives"],last["negatives"],last["edges"],
                 f"{a:.3f}",f"{b:.3f}",f"{b/a-1:+.2%}",f"{a/b:.2f}×"),"",
            f"可行性传播累计访问 {last['visits']} 条边次。贪心冲突过滤中复用 {last['reused']} 次，"
            f"实际检查 {last['scanned']} 次，复用占比 {last['reused']/max(total,1):.2%}。"
            "这条固定历史用于分离算法开销，不计入主测或成功率。"]
    return "\n".join(out)+"\n"


def manifest(folder):
    return "".join(f"{base.sha(folder/k)}  {k}\n" for k in RAW+OUTPUT)


def analyze(folder,dest=None,workers=0):
    if not dest and manifest(folder)!=(folder/"SHA256SUMS").read_text():
        raise ValueError("archive changed")
    inputs = load(folder,current=dest is not None)
    stable = list(stability(inputs))
    hola = list(hola_stats(inputs))
    diag = list(map(probe_row,inputs[8]))
    prefixes = []
    for v in inputs[-1]["rows"]:
        r = v.copy()
        selected = r.pop("selected")
        r["selected_bits"] = int(selected,16).bit_count() if selected is not None else ""
        prefixes.append(r)
    output = {"RESULTS.md":render(inputs,stable,hola,diag)}
    for name,rows in (("comparison.csv",list(comparison(inputs))),("stability.csv",stable),
                      ("hola.csv",hola),("profile.csv",diag),("prefixes.csv",prefixes)):
        output[name] = old.csv_text(tuple(rows[0]),rows)
    if workers:
        replay(inputs,workers)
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
          sum(r["trials"] for r in hola[1:]),"HOLA pairs and",len(prefixes),"matching prefixes")
    return inputs


if __name__=="__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--from-run",type=Path)
    parser.add_argument("--archive",type=Path,default=run.ARCHIVE)
    parser.add_argument("--workers",type=int,default=0,help="positive to replay every decision")
    args = parser.parse_args()
    analyze(args.from_run or args.archive,args.archive if args.from_run else None,args.workers)
