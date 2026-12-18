"""Audit the development-only certificate cache study and replay on frozen D."""

import argparse
from collections import defaultdict
from concurrent.futures import ProcessPoolExecutor
from functools import partial
from hashlib import sha256
import json
import math
from multiprocessing import get_context
from pathlib import Path
import shutil
from statistics import median

from . import chc_cached as run, chc_report as old, chc_shared_budget_report as checks
from .chc_cached import D, E, METHODS, base, pairs, netbsd, pinned
from .chc_elastic_report import aggregate, summary
from .chc_layers_report import line, solved, delta
from .chc_refinement_report import stage
from .chc_relation_cert_report import replay_task
from .chc_search_report import population

RAW = ("settings.json","runs.csv","checks.csv","extra.csv","slots.csv","loaded.csv")
OUTPUT = ("syntax.csv","comparison.csv","stability.csv","netbsd.csv","RESULTS.md")
HIST = "prior-D"
NAMES = {D:"冻结 D", E:"证书缓存 E1", HIST:"上轮 D"}


def settings(cfg, current):
    cpus,load = cfg["cpus"],cfg["load"]
    opts = cfg["methods"]
    for group in (cpus,load):
        if (not group or any(type(i)!=int or i<0 for i in group) or sorted(set(group))!=group
                or len(group)>opts[D]["cpus"]):
            raise ValueError("invalid CPU assignment")
    if cfg!=dict(run.metadata(cpus,load),methods=opts):
        raise ValueError("changed runner, schedule or prior archive")
    if set(opts)!=set(METHODS) or opts[D]["solver_sha256"]!=netbsd.SOURCE:
        raise ValueError("wrong control")
    if current and opts[E]["solver_sha256"]!=pinned.fingerprint(pairs.bench.ROOT/"loopinv"):
        raise ValueError("solver changed since snapshot")
    for m in METHODS:
        expected = dict(opts[D],method=m,solver_sha256=opts[m]["solver_sha256"],
                        timeout_ms=base.LIMIT_MS,address_space=base.LIMIT_AS,workers=len(cpus),
                        dev_sha256=run.chc26.PARTITIONS["dev"],upstream=run.chc26.src.REVISION,
                        timer_sha256=base.sha(Path(base.__file__)),
                        worker_sha256=base.sha(Path(pairs.bench.__file__)),
                        runner_sha256=base.sha(Path(pairs.chc_portfolio.__file__)))
        if opts[m]!=expected:
            raise ValueError("incomparable solver settings")


def validate(rows, ids, trials, cpus, *, slots=False):
    if slots:
        expected = [(netbsd.TARGET,t,m,cpu) for batch in run.slot_order(cpus)
                    for cpu,t,ms in batch for m in ms]
    else:
        expected = [(h,t,m) for h,t,ms in run.order(ids,trials) for m in ms]
    actual = [(r["sha256"],int(r["trial"]),r["method"]) +
              ((int(r["cpu"]),) if slots else ()) for r in rows]
    if actual!=expected:
        raise ValueError("missing, reordered or unexpected trials")
    for left,right in zip(rows[::2],rows[1::2],strict=True):
        if left["cpu"]!=right["cpu"] or int(left["cpu"]) not in cpus:
            raise ValueError("unpaired CPUs")
    for r in rows:
        if not math.isfinite(float(r["cpu_ms"])) or float(r["cpu_ms"])<0:
            raise ValueError("invalid CPU time")
        meta = json.loads(r["details"] or "{}")
        if not isinstance(meta,dict) or set(meta)-{"pair_stats","location_stats"}:
            raise ValueError("invalid stage information")
        ctx = meta.get("pair_stats",{}).get("contexts",{})
        if stage(r)=="contexts" and (ctx.get("stop")!="proved" or not 1<=ctx["rounds"]<=512):
            raise ValueError("unconfirmed context proof")
        if slots:
            checks.rows({netbsd.TARGET},r["method"],[r])
    if not slots:
        for m in METHODS:
            for t in trials:
                checks.rows(ids,m,(r for r in rows if r["method"]==m and int(r["trial"])==t))


def load(folder, current=False):
    cfg = json.loads((folder/"settings.json").read_text())
    settings(cfg,current)
    info = population()
    prior,focus = run.history()
    if info.keys()!=prior.keys() or any(info[h]["input"]!=prior[h]["input"] for h in info):
        raise ValueError("development list mismatch")
    main,focus_rows,extra,normal,loaded = [
        list(old.read_table(folder/name,pairs.FIELDS)) for name in RAW[1:]]
    validate(main,info,[0],cfg["cpus"])
    validate(focus_rows,focus,range(1,pairs.TRIALS+1),cfg["cpus"])
    validate(extra,run.changes(prior,focus,main),range(1,pairs.EXTRA+1),cfg["cpus"])
    for rows,key in ((normal,"cpus"),(loaded,"load")):
        validate(rows,[netbsd.TARGET],(),cfg[key],slots=True)
    data = {m:{r["sha256"]:r for r in main if r["method"]==m} for m in METHODS}
    data[HIST] = {h:dict(status=r[D]) for h,r in prior.items()}
    repeats = defaultdict(list)
    for r in focus_rows+extra:
        repeats[r["method"],r["sha256"]].append(r)
    for h,r in info.items():
        votes = [data[m][h] for m in data]
        votes += [dict(status=r[k]) for k in ("spacer","golem","ice-dt")]
        votes += [v for m in METHODS for v in repeats.get((m,h),())]
        if h==netbsd.TARGET:
            votes += normal+loaded
        if old.conflicts(dict(enumerate(votes)),r["label"]):
            raise ValueError("conflicting verdict "+h)
    return cfg,info,data,focus,repeats,normal,loaded


def replay(inputs,workers):
    _,info,data,_,repeats,normal,loaded = inputs
    verified = {h:[v for m in METHODS for v in (data[m][h],*repeats.get((m,h),()))
                   if old.decision(v)] for h in info}
    verified[netbsd.TARGET].extend(v for v in normal+loaded if old.decision(v))
    with (pinned.package(commit=netbsd.COMMIT,source_sha256=netbsd.SOURCE) as frozen,
          ProcessPoolExecutor(workers,mp_context=get_context("spawn")) as pool):
        jobs = ((h,raw,verified[h]) for h,raw in run.chc26.load_dev() if verified[h])
        results = list(pool.map(partial(replay_task,package=frozen),jobs))
    n,models = map(sum,zip(*results))
    if n!=sum(map(len,verified.values())):
        raise ValueError("missing replays")
    print("Replayed",n,"decisions including",models,"relation models on",netbsd.COMMIT[:7])


def winning_context(row):
    if stage(row)=="contexts":
        return json.loads(row["details"])["pair_stats"]["contexts"]
    return {}


def comparison(inputs):
    _,info,data,focus,repeats,*_ = inputs
    for h,r in sorted(info.items()):
        row = {k:r[k] for k in ("sha256","input","family","group","shape","label")}
        row.update(focus=int(h in focus),prior_D=data[HIST][h]["status"])
        for m in METHODS:
            v = data[m][h]
            row[m] = v["status"]
            row[m+"_stage"] = stage(v)
            ctx = winning_context(v)
            row[m+"_context_ms"] = ctx.get("elapsed_ms","")
            row[m+"_context_rounds"] = ctx.get("rounds","")
            for k in ("cpu","elapsed_ms","cpu_ms","import_ms","ice_ms","rounds","queries"):
                row[m+"_"+k] = v[k]
            row[m+"_repeat_solved"] = sum(map(old.decision,repeats[m,h])) if (m,h) in repeats else ""
        row["repeats"] = len(repeats.get((D,h),[]))
        for status in old.DECISIONS:
            row[status+"_change"] = checks.change(row[D],row[E],status)
        yield row


def compare_pairs(groups):
    left,right = groups[D],groups[E]
    matches = [(old.decision(a),old.decision(b)) for a,b in zip(left,right,strict=True)]
    row = dict(trials=len(matches),D_only=matches.count((True,False)),
               E1_only=matches.count((False,True)),both=matches.count((True,True)),
               neither=matches.count((False,False)))
    for m in METHODS:
        row.update({m+"_"+k:v for k,v in summary(groups[m]).items()})
    return row


def stability(inputs):
    _,info,data,focus,repeats,*_ = inputs
    for h in sorted({h for _,h in repeats},key=lambda h:(h not in focus,info[h]["input"])):
        row = dict(sha256=h,input=info[h]["input"],family=info[h]["family"],focus=int(h in focus))
        for m in METHODS:
            row[m+"_main"] = data[m][h]["status"]
        row.update(compare_pairs({m:repeats[m,h] for m in METHODS}))
        yield row


def netbsd_stats(inputs):
    cfg,_,_,_,repeats,normal,loaded = inputs
    for name,cpus,rows in (("mixed",cfg["cpus"],None),("slots",cfg["cpus"],normal),
                           ("loaded",cfg["load"],loaded)):
        groups = {m:repeats[m,netbsd.TARGET] if rows is None else [v for v in rows if v["method"]==m]
                  for m in METHODS}
        row = dict(group=name,cpus=len(cpus),**compare_pairs(groups))
        for m in METHODS:
            winners = [v for v in groups[m] if stage(v)=="contexts"]
            ctx = [json.loads(v["details"])["pair_stats"]["contexts"] for v in winners]
            row[m+"_contexts"] = len(ctx)
            row[m+"_context_ms"] = median(c["elapsed_ms"] for c in ctx) if ctx else ""
            row[m+"_context_rounds"] = median(c["rounds"] for c in ctx) if ctx else ""
            row[m+"_timeouts"] = sum(v["status"]=="TIMEOUT" for v in groups[m])
        yield row


SYNTAX_FIELDS = ("source_sha256","chars","first","plain_ms","cached_ms","plain_sha256","cached_sha256")


def certificate_texts(inputs):
    """Use unique NetBSD context proofs only, never failed candidates."""
    _,_,data,_,repeats,normal,loaded = inputs
    h = netbsd.TARGET
    rows = [v for m in METHODS for v in (data[m][h],*repeats[m,h])]
    return {sha256(r["certificate"].encode()).hexdigest():r["certificate"]
            for r in rows+normal+loaded if r["status"]=="PROVED" and stage(r)=="contexts"}


def syntax_study(texts):
    """Compare conversions of each rebuilt root outside the timed solver runs."""
    import ast
    from time import perf_counter_ns

    import z3
    from loopinv.chc import parse_chc
    from loopinv.congruence import InvariantParser
    from loopinv.relational import _syntax

    loop = parse_chc(netbsd.target().decode(),timeout_ms=30000).loop
    parser = InvariantParser(loop.names)
    variables = set(loop.state)
    for i,(digest,text) in enumerate(sorted(texts.items())):
        root = z3.simplify(parser.boolean(parser.parse(text,"invariant"),loop.state))
        order = (False,True) if i%2==0 else (True,False)
        row = dict(source_sha256=digest,chars=len(text),first="cached" if order[0] else "plain")
        for enabled in order:
            name = "cached" if enabled else "plain"
            start = perf_counter_ns()
            tree = _syntax(root,variables,memoize=enabled)
            row[name+"_ms"] = (perf_counter_ns()-start)/1_000_000
            row[name+"_sha256"] = sha256(ast.unparse(tree).encode()).hexdigest()
            del tree
        yield row


def check_syntax(rows,texts):
    if [r["source_sha256"] for r in rows]!=sorted(texts):
        raise ValueError("changed NetBSD certificate cohort")
    for i,r in enumerate(rows):
        if (int(r["chars"])!=len(texts[r["source_sha256"]]) or r["first"]!=("cached" if i%2 else "plain")
                or not r["plain_sha256"] or r["plain_sha256"]!=r["cached_sha256"]
                or not all(0<float(r[k])<math.inf for k in ("plain_ms","cached_ms"))):
            raise ValueError("non-equivalent serialization or invalid timing")


def render(inputs,stable,net,syntax):
    cfg,info,data,focus,repeats,_,_ = inputs
    common = solved(data[D]) & solved(data[E])
    n = len(info)
    out = ["# CHC-COMP 2026 LIA-Lin 开发集 · 上下文证书缓存","",
           "[逐程序对照](comparison.csv) · [波动统计](stability.csv) · [NetBSD 对照](netbsd.csv) · "
           "[配置](settings.json) · [主测](runs.csv) · [重点复测](checks.csv) · [变化项](extra.csv)","",
           f"冻结 D 来自 `{netbsd.COMMIT[:7]}` 的 `{D}`。E1 使用 `{E}`，"
           "仅在上下文候选转为 Python 语法树时缓存重复子式，复用时复制对应子树，保留原有检查与预算。"
           f"主测使用 {len(cfg['cpus'])} 个绑定逻辑 CPU 的并发槽。每个输入每版启动独立进程，"
           "限 10 秒、1 GiB，配对使用同一槽。按输入摘要排序，交替两版的先后次序，复测时逐轮反转。"
           "仅评测开发集。","",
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
    out += ["","主测每个输入每版一次。所有复测独立报告，不回填主测。端到端墙钟包括启动、输入导入、求解及原始规则核验，"
            "累计值是各进程耗时的和，CPU 时间为子进程用户态与内核态之和。未解决项在 PAR-2 中计 20 秒。独立重放另计。","",
            line("比较","保留证明","新增证明","丢失证明","保留检错","新增检错","丢失检错"),
            line("---",*(["---:"]*6))]
    for x,y in ((D,E),(HIST,E),(HIST,D)):
        out.append(line(f"{NAMES[x]} → {NAMES[y]}",*(v for status in old.DECISIONS
                        for v in delta(data[x],data[y],status))))
    out += ["","主对照取同批冻结 D。另列[上轮 D](../elastic/RESULTS.md)以识别冻结版本重复运行时自身的波动。","",
            "## NetBSD 的成对复测","",
            "混合复测来自预选的七个程序。其余两组只运行同一个 NetBSD 开发样本，分别见[标准负载](slots.csv)和[较高负载](loaded.csv)。"
            f"每槽 {run.SLOT_TRIALS} 对，每批同时启动两种版本，全部结束后在各槽交换版本，按批次轮换先后。"
            "三组均使用主测工作进程，未安装上轮分段计时探针。","",
            line("复测","配对数","D 获证","E1 获证","同时获证","仅 D","仅 E1","都未决","D 平均 s","E1 平均 s"),
            line("---",*(["---:"]*9))]
    def title(r):
        return f'{r["cpus"]} 槽' + ("混合" if r["group"]=="mixed" else "专项")
    for r in net:
        out.append(line(title(r),r["trials"],*(f'{r[m+"_proved"]/r["trials"]:.1%}' for m in METHODS),
                        r["both"],r["D_only"],r["E1_only"],r["neither"],
                        *(f'{r[m+"_mean_ms"]/1000:.3f}' for m in METHODS)))
    out += ["",line("复测","版本","获证 / 总数","超时","端到端中位 s","平均 CPU s","上下文获证数","获证时上下文中位 ms","轮数中位"),
            line("---","---",*(["---:"]*7))]
    for r in net:
        for m in METHODS:
            value = r[m+"_context_ms"]
            out.append(line(title(r),NAMES[m],f'{r[m+"_proved"]}/{r["trials"]}',r[m+"_timeouts"],
                            f'{r[m+"_median_ms"]/1000:.3f}',f'{r[m+"_mean_cpu_ms"]/1000:.3f}',
                            r[m+"_contexts"],f"{value:.2f}" if value!="" else "—",r[m+"_context_rounds"] or "—"))
    out += ["","端到端均值和中位数含超时。上下文时间和轮数只统计直接由该阶段获证的运行，"
            "两版获证样本的构成可能不同。几个批次共享机器负载，同一程序的重复结果只作描述性比较。","",
            "## 相同表达式的转换成本",""]
    if syntax:
        plain,cached = [median(float(r[k+"_ms"]) for r in syntax) for k in ("plain","cached")]
        out += [f"把本轮通过上下文获证的 NetBSD 文本去重，得到 {len(syntax)} 份[转换记录](syntax.csv)。"
                "离线逐份解析并简化，在同一个 Z3 根表达式上交替先后测试 E1 内部的无缓存和有缓存转换。"
                f"两种转换经 ast.unparse 后逐份文本哈希相同。转换耗时中位数为 {plain:.2f} ms 与 {cached:.2f} ms"
                f"（{cached/plain-1:+.2%}）。只计 Z3 到 Python AST 这一段，重建的根表达式可能和搜索现场结构不同。"
                "这些离线时间不计入主测或复测。",""]
    else:
        out += ["没有可用的上下文证书。",""]
    out += ["## 求解开销","",
            line("范围","程序数","指标","D","E1","E1 − D","变化"),
            line("---","---:","---","---:","---:","---:","---:")]
    contexts = {h for h in common if all(stage(data[m][h])=="contexts" for m in METHODS)}
    for title_,group in (("全部",info),("共同解决",common),("共同证明",solved(data[D],"PROVED") & common),
                         ("共同检错",solved(data[D],"VIOLATED") & common),
                         ("共同由上下文获证",contexts)):
        if not group:
            continue
        fields = [("elapsed_ms","墙钟 s"),("cpu_ms","CPU s")]
        if group is not info:
            fields += [("queries","查询次数"),("rounds","搜索轮数")]
        for key,label in fields:
            values = [aggregate([data[m][h] for h in sorted(group)],key) for m in METHODS]
            a,b = (v/1000 if key.endswith("_ms") else v for v in values)
            p = 2 if key.endswith("_ms") else 0
            out.append(line(title_,len(group),label,f"{a:.{p}f}",f"{b:.{p}f}",f"{b-a:+.{p}f}",
                            f"{(b-a)/a:+.2%}" if a else "—"))
    if contexts:
        a,b = [sum(winning_context(data[m][h])["elapsed_ms"] for h in sorted(contexts))/1000 for m in METHODS]
        faster = sum(winning_context(data[E][h])["elapsed_ms"]<winning_context(data[D][h])["elapsed_ms"]
                     for h in contexts)
        same = sum(data[D][h]["certificate"]==data[E][h]["certificate"] for h in contexts)
        out.append(line("共同由上下文获证",len(contexts),"仅上下文 s",f"{a:.2f}",f"{b:.2f}",
                        f"{b-a:+.2f}",f"{b/a-1:+.2%}" if a else "—"))
        out += ["",f"两版均由上下文获证的 {len(contexts)} 个输入中，E1 的上下文阶段在 {faster} 个上更快，"
                f"{same} 个输入两版的候选文本完全相同。搜索路径可能不同。"]
    out += ["","查询和轮数只统计共同解决项，超时后缺失的内部计数无法当作零次。查询为求解器报告的合计，不含导入及独立重放。"
            "缓存只在上下文证书生成时使用，其他阶段的耗时也会受调度、机器负载和搜索路径影响。","",
            "## 七个预选波动程序","",
            f"每项额外复测 {pairs.TRIALS} 对。表中各组独立统计，同一轮仅一方获得确定结论的次数单列。","",
            line("程序","D 主测","E1 主测","D 复测解决","E1 复测解决","仅 D","仅 E1","D 中位 s","E1 中位 s"),
            line("---",*(["---:"]*8))]
    for r in stable:
        if r["focus"]:
            out.append(line(r["family"],*(r[m+"_main"] for m in METHODS),
                            *(f'{r[m+"_solved"]}/{r["trials"]}' for m in METHODS),r["D_only"],r["E1_only"],
                            *(f'{r[m+"_median_ms"]/1000:.3f}' for m in METHODS)))
    out += ["","## 主测或历史判定变化的程序","",
            f"除预选程序外，两版主测中任一版与上轮 D 的判定不同就额外复测 {pairs.EXTRA} 对。"
            "主测退化即使在复测中恢复也计为丢失。","",
            line("程序","上轮 D","D","E1","D 复测解决","E1 复测解决","D 主测阶段","E1 主测阶段"),
            line("---","---","---","---","---:","---:","---","---")]
    for r in stable:
        h = r["sha256"]
        if len({data[m][h]["status"] for m in data})>1:
            out.append(line(info[h]["input"],*(data[m][h]["status"] for m in (HIST,D,E)),
                            *(f'{r[m+"_solved"]}/{r["trials"]}' for m in METHODS),
                            *(stage(data[m][h]) or "—" for m in METHODS)))
    return "\n".join(out)+"\n"


def manifest(folder):
    return "".join(f"{base.sha(folder/name)}  {name}\n" for name in RAW+OUTPUT)


def analyze(folder,dest=None,workers=0):
    if dest is None and manifest(folder)!=(folder/"SHA256SUMS").read_text():
        raise ValueError("changed archive")
    inputs = load(folder,current=dest is not None)
    if workers:
        replay(inputs,workers)
    stable = list(stability(inputs))
    net = list(netbsd_stats(inputs))
    texts = certificate_texts(inputs)
    syntax = list(syntax_study(texts) if dest else old.read_table(folder/"syntax.csv",SYNTAX_FIELDS))
    check_syntax(syntax,texts)
    outputs = {"syntax.csv":old.csv_text(SYNTAX_FIELDS,syntax),"RESULTS.md":render(inputs,stable,net,syntax)}
    for name,rows in (("comparison.csv",list(comparison(inputs))),("stability.csv",stable),("netbsd.csv",net)):
        outputs[name] = old.csv_text(tuple(rows[0]),rows)
    if dest is None:
        if any((folder/k).read_text(encoding="utf-8")!=v for k,v in outputs.items()):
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
    print("Verified",len(inputs[1]),"pairs,",sum(r["trials"] for r in stable),"mixed repeats,",
          sum(r["trials"] for r in net[1:]),"NetBSD pairs")
    return inputs


if __name__=="__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--from-run",type=Path)
    parser.add_argument("--archive",type=Path,default=run.ARCHIVE)
    parser.add_argument("--workers",type=int,default=0,help="positive to replay certificates")
    args = parser.parse_args()
    analyze(args.from_run or args.archive,args.archive if args.from_run else None,args.workers)
