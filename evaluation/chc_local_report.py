"""Audit the incremental local separator experiment, including independently checked decisions."""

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

from . import chc_local as run, chc_local_study as study, chc_report as old
from . import chc_shared_budget_report as checks
from . import chc_netbsd_report as net
from .chc_local import E3,E4,METHODS,HOLA,NETBSD,pairs,base,pinned
from .chc_elastic_report import summary,aggregate
from .chc_layers_report import line,solved,delta
from .chc_refinement_report import stage
from .chc_regions_report import validate_hola,hola_row,middle
from .chc_relation_cert_report import replay_task
from .chc_search_report import population

SPECIAL = tuple(name for name,_,_ in run.cohorts([0],[0]))
RAW = ("settings.json","runs.csv","checks.csv","extra.csv",*SPECIAL,
       "probe.json","hola.jsonl","netbsd.jsonl","pressure.jsonl","history.json.gz")
OUTPUT = ("comparison.csv","stability.csv","targeted.csv","hola.csv","netbsd.csv","prefixes.csv","RESULTS.md")
TARGETS = {HOLA:"HOLA/31",NETBSD:"NetBSD"}
HIST = "prior-E3"
NAMES = {E3:"冻结 E3",E4:"增量局部析取 E4",HIST:"上轮 E3"}


def settings(cfg,current):
    cpus,load,opts = cfg["cpus"],cfg["load"],cfg["methods"]
    if set(opts)!=set(METHODS) or opts[E3]["solver_sha256"]!=run.SOURCE:
        raise ValueError("wrong E3 snapshot")
    for group in (cpus,load):
        if (not group or sorted(set(group))!=group or any(type(i)!=int or i<0 for i in group)
                or len(group)>opts[E3]["cpus"]):
            raise ValueError("invalid CPU group")
    if cfg!=dict(run.metadata(cpus,load),methods=opts):
        raise ValueError("changed development protocol")
    if current and opts[E4]["solver_sha256"]!=pinned.fingerprint(pairs.bench.ROOT/"loopinv"):
        raise ValueError("solver changed after snapshot")
    for m in METHODS:
        expected = dict(opts[E3],method=m,solver_sha256=opts[m]["solver_sha256"],
                        timeout_ms=base.LIMIT_MS,address_space=base.LIMIT_AS,workers=len(cpus),
                        dev_sha256=run.chc26.PARTITIONS["dev"],upstream=run.chc26.src.REVISION,
                        timer_sha256=base.sha(Path(base.__file__)),
                        worker_sha256=base.sha(Path(pairs.bench.__file__)),
                        runner_sha256=base.sha(Path(pairs.chc_portfolio.__file__)))
        if opts[m]!=expected:
            raise ValueError("incomparable environments")


def validate(rows,ids,trials,cpus,*,slots=False):
    if slots:
        target, = ids
        expected = [(target,t,m,c) for batch in run.waves(cpus) for c,t,ms in batch for m in ms]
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
        if "local_reused" in loc and r["method"]!=E4:
            raise ValueError("incremental counters on E3")
        if slots:
            checks.rows({target},r["method"],[r])
    if not slots:
        for t in trials:
            for m in METHODS:
                checks.rows(ids,m,(r for r in rows if r["method"]==m and int(r["trial"])==t))


def validate_prefixes(trace):
    counts = trace["counts"]
    size = trace["size"]
    if not 0<size<=524288 or not 0<len(counts)<=512 or type(trace["natural"])!=bool:
        raise ValueError("invalid history size")
    offset = 0
    for start,length,extra,width in trace["blocks"]:
        if start!=offset or not 0<=extra<=length or width<=0 or (length-extra)%width:
            raise ValueError("invalid column layout")
        offset += length
    if offset!=size or list(counts[-1])!=[len(trace[k]) for k in ("pos","neg","edges")]:
        raise ValueError("truncated history")
    for prev,cur in zip(counts,counts[1:]):
        if sorted(y-x for x,y in zip(prev,cur,strict=True))!=[0,0,1]:
            raise ValueError("nonmonotonic sample counts")
    points = trace["pos"]+trace["neg"]+[p for edge in trace["edges"] for p in edge]
    if any(not 0<=int(v,16)<1<<size for v in points):
        raise ValueError("out-of-range column")
    for r,reference in zip(trace["rows"],study.compare(trace),strict=True):
        for k in ("full_ns","incremental_ns"):
            if not 0<r[k]<math.inf:
                raise ValueError("invalid timer")
            reference[k] = r[k]
        if json.loads(json.dumps(r))!=json.loads(json.dumps(reference)):
            raise ValueError("changed local choice or work count")


def validate_diag(cfg,diag):
    cpus = cfg["cpus"]
    validate_hola(cfg,diag[HOLA],experiment=SimpleNamespace(schedule=run.waves))
    for h,records in diag.items():
        plan = list(run.waves(cpus))
        if h==NETBSD:
            plan.extend(list(run.waves(cfg["load"]))[:2])
        expected = [(c,t,m) for batch in plan for c,t,ms in batch for m in ms]
        if [(r["cpu"],r["trial"],r["arm"]) for r in records]!=expected:
            raise ValueError("wrong CPU or arm in diagnostic")
        for r in records:
            if (r["sha256"]!=h or r["status"] not in ("TIMEOUT","UNKNOWN","PROVED")
                    or not 0<r["elapsed_ms"]<=base.LIMIT_MS or not 0<=r["cpu_ms"]<math.inf
                    or (r["status"]=="TIMEOUT" and r["elapsed_ms"]!=base.LIMIT_MS)
                    or bool(r.get("certificate"))!=(r["status"]=="PROVED")):
                raise ValueError("invalid timing result")
            if h==NETBSD:
                net.validate_context(dict(r,mode=r["arm"]))
                meta = r["context"]["meta"]
                if meta["caches"]!={"cache_certificate":True,"cache_atoms":True}:
                    raise ValueError("context caches disabled")
            elif r["status"]=="PROVED":
                stats = r["location"]["stats"]
                if stats.get("local_rounds") and ("local_reused" in stats)!=(r["arm"]==E4):
                    raise ValueError("wrong local selector")


def load(folder,current=False):
    csv.field_size_limit(4<<20)
    cfg = json.loads((folder/"settings.json").read_text())
    settings(cfg,current)
    info = population()
    prior,focus = run.history()
    if info.keys()!=prior.keys() or any(info[h]["input"]!=prior[h]["input"] for h in info):
        raise ValueError("wrong development cohort")
    main,mixed,extra = [list(old.read_table(folder/k,pairs.FIELDS)) for k in RAW[1:4]]
    validate(main,info,[0],cfg["cpus"])
    validate(mixed,focus,range(1,pairs.TRIALS+1),cfg["cpus"])
    validate(extra,run.changes(prior,focus,main),range(1,pairs.EXTRA+1),cfg["cpus"])
    groups = {h:[] for h in TARGETS}
    for name,h,cpus in run.cohorts(cfg["cpus"],cfg["load"]):
        rows = list(old.read_table(folder/name,pairs.FIELDS))
        validate(rows,[h],(),cpus,slots=True)
        groups[h].append(rows)
    if json.loads((folder/"probe.json").read_text())!=study.config(cfg):
        raise ValueError("changed diagnostic configuration")
    diag = {h:[json.loads(s) for s in (folder/k).read_text().splitlines()]
            for h,k in ((HOLA,"hola.jsonl"),(NETBSD,"netbsd.jsonl"))}
    if len(diag[NETBSD])!=2*run.TRIALS*len(cfg["cpus"]):
        raise ValueError("incomplete regular context study")
    diag[NETBSD].extend(json.loads(s) for s in (folder/"pressure.jsonl").read_text().splitlines())
    validate_diag(cfg,diag)
    traces = json.loads(gzip.decompress((folder/"history.json.gz").read_bytes()))
    if [r["input"] for r in traces]!=study.targets():
        raise ValueError("wrong selection histories")
    for r in traces:
        validate_prefixes(r)
    data = {m:{r["sha256"]:r for r in main if r["method"]==m} for m in METHODS}
    data[HIST] = {h:dict(status=r[E3]) for h,r in prior.items()}
    repeats = defaultdict(list)
    for v in mixed+extra:
        repeats[v["method"],v["sha256"]].append(v)
    for h,r in info.items():
        votes = [data[m][h] for m in data]
        votes += [dict(status=r[k]) for k in ("spacer","golem","ice-dt")]
        votes += [v for m in METHODS for v in repeats.get((m,h),())]
        if h in TARGETS:
            votes += [v for g in groups[h] for v in g]+diag[h]
        if old.conflicts(dict(enumerate(votes)),r["label"]):
            raise ValueError("conflicting decision "+h)
    return cfg,info,data,focus,repeats,groups,diag,traces


def replay(inputs,workers):
    _,info,data,_,repeats,groups,diag,_ = inputs
    found = {h:[r for m in METHODS for r in (data[m][h],*repeats.get((m,h),()))
                if old.decision(r)] for h in info}
    for h in TARGETS:
        found[h].extend(r for g in [*groups[h],diag[h]] for r in g if old.decision(r))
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
        row.update(focus=int(h in focus),prior_E3=data[HIST][h]["status"])
        for m in METHODS:
            v = data[m][h]
            row[m] = v["status"]
            row[m+"_stage"] = stage(v)
            for k in ("cpu","elapsed_ms","cpu_ms","import_ms","ice_ms","queries","rounds"):
                row[m+"_"+k] = v[k]
            loc = json.loads(v["details"] or "{}").get("location_stats",{})
            for k in ("elapsed_ms","mask_rounds","mask_columns","local_rounds","edge_visits",
                      "reused_filters","scanned_filters","local_rows","local_reused","local_pairs","local_edge_scans"):
                row[m+"_location_"+k] = loc.get(k,"")
            row[m+"_repeat_solved"] = sum(map(old.decision,repeats[m,h])) if (m,h) in repeats else ""
        row["repeats"] = len(repeats.get((E3,h),[]))
        for status in old.DECISIONS:
            row[status+"_change"] = checks.change(row[E3],row[E4],status)
        yield row


def paired(a,b):
    votes = [(old.decision(x),old.decision(y)) for x,y in zip(a,b,strict=True)]
    row = dict(trials=len(votes),both=votes.count((True,True)),E3_only=votes.count((True,False)),
               E4_only=votes.count((False,True)),neither=votes.count((False,False)))
    for m,group in ((E3,a),(E4,b)):
        row.update({m+"_"+k:v for k,v in summary(group).items()})
    return row


def stability(inputs):
    _,info,data,focus,repeats,*_ = inputs
    for h in sorted({h for _,h in repeats},key=lambda h:(h not in focus,info[h]["input"])):
        row = dict(sha256=h,input=info[h]["input"],family=info[h]["family"],focus=int(h in focus))
        row.update({m+"_main":data[m][h]["status"] for m in METHODS})
        row.update(paired(repeats[E3,h],repeats[E4,h]))
        yield row


def probes(inputs,h):
    cut = 2*run.TRIALS*len(inputs[0]["cpus"])
    records = inputs[6][h]
    yield "分段计时",inputs[0]["cpus"],records[:cut]
    if h==NETBSD:
        yield "高负载计时",inputs[0]["load"],records[cut:]


def target_stats(inputs,h):
    cfg,_,_,_,repeats,cohorts,diagnostics,_ = inputs
    regular,loaded,light = cohorts[h]
    for label,cpus,rows in (("混合",cfg["cpus"],None),("专项",cfg["cpus"],regular),
                            ("专项",cfg["load"],loaded),("低负载",cfg["cpus"][::2],light),
                            *probes(inputs,h)):
        groups = {m:repeats[m,h] if rows is None else
                  [r for r in rows if r.get("method",r.get("arm"))==m] for m in METHODS}
        row = dict(target=TARGETS[h],group=f"{len(cpus)} 槽{label}",**paired(groups[E3],groups[E4]))
        for m,group in groups.items():
            wins = [v for v in group if v["status"]=="PROVED"]
            row[m+"_success_ms"] = middle(wins,"elapsed_ms") if wins else ""
            row[m+"_timeout"] = sum(v["status"]=="TIMEOUT" for v in group)
        yield row


def probe_row(v):
    row = hola_row(dict(v,experiment="local"))
    for k in ("local_rows","local_reused","local_edge_scans","local_pairs"):
        row[k] = v["location"]["stats"].get(k,"")
    return row


def profile(rows):
    out = ["## HOLA/31 位置学习的分段计时","",
           "[阶段明细](hola.csv) · [逐轮日志](hola.jsonl) · [配置](probe.json)","",
           "另起一批进程，两版使用相同的分段计时探针。维持各自原始搜索、预算和验证流程。"
           "阶段按单次运行累加后取中位数，单位为 ms。未进入的阶段不计入对应中位数。","",
           line("阶段","E3","E4"),line("---","---:","---:")]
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
    out += ["","### 进入局部析取后的成本","",
            line("版本","进入次数","获证","局部轮数中位","单轮局部选择中位 ms","累计局部选择中位 ms","累计新建行数中位"),
            line("---",*(["---:"]*6))]
    for m,g in zip(METHODS,groups,strict=True):
        local = [r for r in g if r["local_rounds"]]
        cost = [r["local"]/r["local_rounds"] for r in local]
        out.append(line(NAMES[m],len(local),sum(v["status"]=="PROVED" for v in local),
                        middle(local,"local_rounds"),f"{median(cost):.3f}" if cost else "—",
                        middle(local,"local"),middle(local,"local_rows")))
    out += ["","单轮成本先按每次运行求均值，再取中位数。切换到局部析取前的轨迹可能不同，"
            "未调用局部选择器的运行不会从本次代码改动中直接获益。"]
    return out


def net_row(v):
    row = net.timing(dict(v,mode=v["arm"]))
    row.update(v["context"]["meta"]["calls"])
    row["outcome"] = "proved" if v["status"]=="PROVED" else net.stop_reason(row)
    return row


def net_section(rows):
    out = [f"## NetBSD 的上下文搜索 · {rows[0]['group']}","",
           "[分阶段明细](netbsd.csv) · [普通负载日志](netbsd.jsonl) · [高负载日志](pressure.jsonl)","",
           "两版开启相同的区域原子与证书缓存。表中报告每次运行累计耗时的中位数，单位为 ms。"
           "缺失阶段不计入中位数。归纳查询包含 Z3 检查与求解器状态更新。","",
           line("版本","获证","局部析取调用次数","不同初始历史","不同反例序列","不同证书","未决原因"),
           line("---","---:","---:","---:","---:","---:","---")]
    groups = [[v for v in rows if v["mode"]==m] for m in METHODS]
    for m,g in zip(METHODS,groups,strict=True):
        stops = Counter(v["outcome"] for v in g if v["status"]!="PROVED")
        out.append(line(NAMES[m],f'{summary(g)["proved"]}/{len(g)}',sum(v["local"] for v in g),
                        *(len({v[k] for v in g if v[k]}) for k in ("history","path","candidate")),
                        "、".join(f"{k} × {n}" for k,n in sorted(stops.items())) or "无"))
    out += ["",line("版本","状态","次数","轮数","初始预算","预算上限","公式构造","归纳查询","最慢一次归纳查询",
                   "核验前剩余","证书处理","原规则核验","上下文合计"),
            line("---","---",*(["---:"]*11))]
    for m,g in zip(METHODS,groups,strict=True):
        for decided in (True,False):
            subset = [r for r in g if old.decision(r)==decided]
            if subset:
                out.append(line(NAMES[m],"获证" if decided else "未决",len(subset),*(middle(subset,k)
                         for k in ("rounds","initial","ceiling","encode","step","step_max","before_check",
                                   "cert_ms","rules","context_ms"))))
    out += ["","### NetBSD 同槽对照","",
            line("条件","对数","双方获证","仅 E3","仅 E4","双方未决"),line("---",*(["---:"]*5))]
    for key,title in (("history","早期样本相同"),("seed","初始区域相同"),("path","完整反例序列相同"),
                      ("candidate","生成相同证书文本")):
        pairs_ = [(a,b) for a,b in zip(*groups,strict=True) if a[key] and a[key]==b[key]]
        wins = Counter((old.decision(a),old.decision(b)) for a,b in pairs_)
        out.append(line(title,len(pairs_),wins[True,True],wins[True,False],wins[False,True],wins[False,False]))
    out += ["","各行按摘要匹配，可重叠。反例序列摘要也受提前停止影响。证书处理包括序列化、重建和三项验证条件检查。"
            "只有证书可用时才会执行最后的原始规则核验。"]
    return out


def repeat_section(inputs,h,stats):
    name = "hola" if h==HOLA else "netbsd"
    out = ["",f"## {TARGETS[h]} 配对复测","",
           f"[普通]({name}-slots.csv) · [高负载]({name}-loaded.csv) · [低负载]({name}-light.csv) · [统计](targeted.csv)","",
           "混合复测中同时运行其他重点程序。专项在各槽位同时跑同一程序，第二批对调版本。"
           "分段计时单列。超时按 10 s 计入均值和中位数。","",
            line("组","E3 获证","E4 获证","双方获证","仅 E3","仅 E4","双方未决",
                 "E3 平均 s","E4 平均 s","E3 中位 s","E4 中位 s","E3 成功中位 s","E4 成功中位 s"),
            line("---",*(["---:"]*12))]
    for row in stats:
        out.append(line(row["group"],*(f'{row[m+"_proved"]}/{row["trials"]}' for m in METHODS),
                        *(row[k] for k in ("both","E3_only","E4_only","neither")),
                        *(f'{float(row[m+"_"+k])/1000:.3f}' if row[m+"_"+k]!="" else "—"
                          for k in ("mean_ms","median_ms","success_ms") for m in METHODS)))
    out += ["","同槽配对控制 CPU 的差异。不同进程的约束查询可能给出不同反例，"
            "成功样本的中位数受成功集合变化影响。",""]
    out += [line("组","E3 平均 CPU s","E4 平均 CPU s","E4 平均墙钟变化"),
            line("---","---:","---:","---:")]
    for row in stats:
        out.append(line(row["group"],*(f'{row[m+"_mean_cpu_ms"]/1000:.3f}' for m in METHODS),
                        f'{row[E4+"_mean_ms"]/row[E3+"_mean_ms"]-1:+.2%}'))
    out += ["","### 各批次获证次数","",
            "每个单元格为该批 E3 / E4 的获证次数。每版每批运行次数等于槽数，"
            "同批内有两种先后顺序。批次间的负载和搜索路径都可能变化。","",
            line("组",*(f"第 {i} 批" for i in range(1,run.TRIALS+1))),
            line("---",*(["---:"]*run.TRIALS))]
    groups = inputs[5][h]+[g for _,_,g in probes(inputs,h)]
    for item,group in zip(stats[1:],groups,strict=True):
        cells = []
        for t in range(1,run.TRIALS+1):
            if not any(int(r["trial"])==t for r in group):
                cells.append("—")
                continue
            cells.append(" / ".join(str(sum(int(r["trial"])==t and r.get("method",r.get("arm"))==m
                                            and r["status"]=="PROVED" for r in group)) for m in METHODS))
        out.append(line(item["group"],*cells))
    return out


def render(inputs,stable,targets,hola,netbsd):
    cfg,info,data,focus,repeats,_,_,traces = inputs
    n = len(info)
    common = solved(data[E3]) & solved(data[E4])
    masks = {h for h in common if all(stage(data[m][h])=="local-or" for m in METHODS)}
    out = ["# CHC-COMP 2026 LIA-Lin 开发集 · 增量局部析取选择","",
           "[逐项判定](comparison.csv) · [稳定性](stability.csv) · [专项复测](targeted.csv) · [配置](settings.json) · "
           "[主测](runs.csv) · [重点复测](checks.csv) · [其他变化项](extra.csv)","",
           f"对照 E3 取自 `{run.COMMIT[:7]}` 的 `{E3}`。E4 为 `{E4}`。主测使用 {len(cfg['cpus'])} 个槽。"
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
    for x,y in ((E3,E4),(HIST,E4),(HIST,E3)):
        out.append(line(f"{NAMES[x]} → {NAMES[y]}",*(v for status in old.DECISIONS
                        for v in delta(data[x],data[y],status))))
    out += ["","主对照为同批冻结 E3，另列[上轮 E3](../incremental/RESULTS.md)以检查重复运行的波动。","",
            "## 求解开销","",line("范围","程序数","指标","E3","E4","E4 − E3","变化"),
            line("---","---:","---","---:","---:","---:","---:")]
    for title,group in (("全部",info),("共同解决",common),("共同证明",common & solved(data[E3],"PROVED")),
                        ("共同检错",common & solved(data[E3],"VIOLATED")),("共同经局部析取获证",masks)):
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
        out.append(line("共同经局部析取获证",len(masks),"仅位置阶段 s",f"{a:.2f}",f"{b:.2f}",
                        f"{b-a:+.2f}",f"{b/a-1:+.2%}" if a else "—"))
        faster = sum(loc[E4][h]<loc[E3][h] for h in masks)
        out += ["",f"两版均经局部析取获证的 {len(masks)} 项中，E4 的位置阶段在 {faster} 项上更快。"]
    out += ["","只有共同解决项可比较实际查询和轮数。查询不含导入与独立重放。"]
    local = [h for h in info if any(stage(data[m][h])=="local-or" for m in METHODS)]
    if local:
        out += ["","### 至少一版经局部析取获证的程序","",
                line("程序","E3 判定","E4 判定","E3 局部轮数","E4 局部轮数","E3 新建行","E4 新建行",
                     "E3 墙钟 s","E4 墙钟 s"),line("---",*(["---:"]*8))]
        for h in sorted(local,key=lambda h:info[h]["input"]):
            g = [data[m][h] for m in METHODS]
            stats = [json.loads(v["details"] or "{}").get("location_stats",{}) for v in g]
            out.append(line(info[h]["input"],*(v["status"] for v in g),
                            *(v.get(k,"—") for k in ("local_rounds","local_rows") for v in stats),
                            *(f'{float(v["elapsed_ms"])/1000:.3f}' for v in g)))
        out += ["","新建行数按轮累加，含单谓词行。未记录的内部数据留空。"
                "通过局部选择器找到的结果也可能只含单谓词。"]
    switches = [h for h in sorted(common) if stage(data[E3][h])!=stage(data[E4][h])]
    if switches:
        out += ["","### 相同结论但获证或检错阶段不同","",
                line("程序","E3 阶段","E4 阶段","E3 墙钟 ms","E4 墙钟 ms"),
                line("---","---","---","---:","---:")]
        for h in switches:
            out.append(line(info[h]["input"],*(stage(data[m][h]) for m in METHODS),
                            *(data[m][h]["elapsed_ms"] for m in METHODS)))
    out += ["","## 七个预选波动程序","",
            line("程序","E3 主测","E4 主测","E3 复测解决","E4 复测解决","仅 E3","仅 E4","E3 中位 s","E4 中位 s"),
            line("---",*(["---:"]*8))]
    for r in stable:
        if r["focus"]:
            out.append(line(r["family"],*(r[m+"_main"] for m in METHODS),
                            *(f'{r[m+"_solved"]}/{r["trials"]}' for m in METHODS),
                            r["E3_only"],r["E4_only"],*(f'{r[m+"_median_ms"]/1000:.3f}' for m in METHODS)))
    out += ["","## 主测或历史判定发生变化的程序","",
            f"重点程序额外跑 {pairs.TRIALS} 对。其他任一版判定与上轮 E3 不同的程序额外跑 {pairs.EXTRA} 对。"
            "复测不覆盖主测的丢失。","",
            line("程序","上轮 E3","E3","E4","E3 复测解决","E4 复测解决","E3 主测阶段","E4 主测阶段"),
            line("---","---","---","---","---:","---:","---","---")]
    for r in stable:
        h = r["sha256"]
        if len({data[m][h]["status"] for m in data})>1:
            out.append(line(info[h]["input"],*(data[m][h]["status"] for m in (HIST,E3,E4)),
                            *(f'{r[m+"_solved"]}/{r["trials"]}' for m in METHODS),
                            *(stage(data[m][h]) or "—" for m in METHODS)))
    for h in TARGETS:
        out += repeat_section(inputs,h,targets[h])
    out += [""]+profile(hola)
    for label in dict.fromkeys(v["group"] for v in netbsd):
        out += [""]+net_section([r for r in netbsd if r["group"]==label])
    out += ["","## 相同反例历史上的候选选择","",
            "[逐轮核对](prefixes.csv) · [输入掩码及选择结果](history.json.gz)","",
            "额外从开发集各采集一条 E4 历史。若实际触发局部析取，使用切换后每轮的输入。"
            "若未切换，离线把末尾至多 32 轮样本交给两个局部选择器。逐轮交替先后顺序，"
            "核对强制正例闭包以及按顺序选出的每一个子句，仅计选择，不含 Z3 与公式构造。","",
            line("程序","样本来源","匹配轮数","E3 新建行","E4 新建行","复用的样本判断","E3 ms","E4 ms","加速比"),
            line("---","---",*(["---:"]*7))]
    for trace in traces:
        steps = trace["rows"]
        a,b = (sum(r[k] for r in steps)/1e6 for k in ("full_ns","incremental_ns"))
        out.append(line(info[trace["input"]]["family"],"实际切换" if trace["natural"] else "离线切换",
                        f"{len(steps)}/{len(steps)}",*(sum(r[k] for r in steps)
                        for k in ("full_rows","new_rows")),steps[-1]["reused"],
                        f"{a:.2f}",f"{b:.2f}",f"{a/b:.2f}×"))
    return "\n".join(out)+"\n"


def manifest(folder):
    return "".join(f"{base.sha(folder/k)}  {k}\n" for k in RAW+OUTPUT)


def analyze(folder,dest=None,workers=0):
    if not dest and manifest(folder)!=(folder/"SHA256SUMS").read_text():
        raise ValueError("archive changed")
    inputs = load(folder,current=dest is not None)
    stable = list(stability(inputs))
    targets = {h:list(target_stats(inputs,h)) for h in TARGETS}
    hola = list(map(probe_row,inputs[6][HOLA]))
    netbsd = [dict(group=f"{len(cpus)} 槽{label}",**net_row(v))
              for label,cpus,g in probes(inputs,NETBSD) for v in g]
    prefixes = []
    for trace in inputs[-1]:
        for v in trace["rows"]:
            r = dict(sha256=trace["input"],natural=int(trace["natural"]),**v)
            choices = r.pop("choices")
            r["clauses"] = len(choices) if choices is not None else ""
            r["pairs"] = sum(a!=-1 for a,_ in choices) if choices is not None else ""
            prefixes.append(r)
    output = {"RESULTS.md":render(inputs,stable,targets,hola,netbsd)}
    for name,rows in (("comparison.csv",list(comparison(inputs))),("stability.csv",stable),
                      ("targeted.csv",targets[HOLA]+targets[NETBSD]),("hola.csv",hola),
                      ("netbsd.csv",netbsd),("prefixes.csv",prefixes)):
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
          sum(r["trials"] for rows in targets.values() for r in rows[1:]),"specialized pairs and",len(prefixes),"matching prefixes")
    return inputs


if __name__=="__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--from-run",type=Path)
    parser.add_argument("--archive",type=Path,default=run.ARCHIVE)
    parser.add_argument("--workers",type=int,default=0,help="positive to replay every decision")
    args = parser.parse_args()
    analyze(args.from_run or args.archive,args.archive if args.from_run else None,args.workers)
