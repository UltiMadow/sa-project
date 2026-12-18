"""Verify and aggregate frozen D context-time probes without re-running the solver."""

import argparse
from collections import Counter
import gzip
import json
from math import ceil, isfinite
from pathlib import Path
from statistics import mean, median

from . import chc_netbsd as run, chc_baseline as base, chc_report as old, pinned
from .chc_layers_report import line
from .chc_netbsd_probe import digest
from .chc_ranked_report import replay_one

FILES = ("settings.json","raw.jsonl.gz","trials.csv","rounds.csv","RESULTS.md")
NAMES = {"plain":"D 无探针","trace":"D 分段计时","certificate":"仅提高证书预留","memo":"仅缓存语法树"}
LABEL = {"init":"初始化查询","bad":"坏状态查询","step":"归纳查询","encode":"区域公式构造",
         "update":"读取模型与合并","syntax":"Z3 转 Python AST","parse":"文本解析",
         "rebuild":"从 AST 重建 Z3 公式","cert_smt":"证书的三项条件检查","cert_ms":"内部证书处理",
         "context_ms":"上下文阶段合计","rules":"原始 Horn 规则核验"}
KINDS = ("init","bad","step")
CERT = ("cert_init","cert_step","cert_exit")


def percentile(values, p):
    return sorted(values)[ceil(p*len(values))-1]


def validate(cfg,rows):
    cpus = cfg["cpus"]
    if len(cpus)<4 or len(cpus)%4 or sorted(set(cpus))!=cpus:
        raise ValueError("unbalanced CPU group")
    expected = run.config(cpus)
    # Offline audits need not use the original Python or Z3 executable.
    for k in ("z3","python"):
        expected[k] = cfg[k]
    if cfg!=expected:
        raise ValueError("different solver, development input or setup")
    schedule = [item for batch in run.schedule(cpus) for item in batch]
    if [(r["cpu"],r["mode"],r["trial"]) for r in rows]!=schedule:
        raise ValueError("incomplete or reordered schedule")
    for r in rows:
        if (r["sha256"]!=run.TARGET or r["status"] not in ("PROVED","TIMEOUT","UNKNOWN")
                or not 0<r["elapsed_ms"]<=base.LIMIT_MS
                or (r["status"]=="TIMEOUT" and r["elapsed_ms"]!=base.LIMIT_MS)
                or not isfinite(r["cpu_ms"]) or r["cpu_ms"]<0):
            raise ValueError("invalid result")
        if bool(r.get("certificate"))!=(r["status"]=="PROVED"):
            raise ValueError("unconfirmed evidence")
        if r["mode"]=="plain":
            if "context" in r:
                raise ValueError("unexpected control probe")
        else:
            validate_context(r)


def validate_context(r):
    ctx = r["context"]
    steps,cert,stats = ctx["steps"],ctx["cert"],ctx["stats"]
    if not 0<len(steps)<=512 or len(steps)-stats["rounds"] not in (0,1):
        raise ValueError("missing context rounds")
    if r["mode"] != "certificate" and any(k=="certificate" for _,k,_,_ in ctx["changes"]):
        raise ValueError("unexpected budget adjustment")
    if r["mode"] != "memo" and "hits" in cert:
        raise ValueError("unexpected memoized conversion")
    if ctx["meta"]["unused_ms"] < -.1:
        raise ValueError("exceeded context ceiling")
    for step in [*steps,cert]:
        for q in step.get("queries",[]):
            if not 0<=q["smt"]<=q["ms"]+.001 or q["kind"] not in (CERT if step is cert else KINDS):
                raise ValueError("invalid nested timer")
    if cert:
        if steps[-1]["queries"][-1]["answer"]!="unsat" or steps[-1]["queries"][-1]["kind"]!="step":
            raise ValueError("certificate without closure")
        if tuple(q["kind"] for q in cert["queries"])!=CERT[:len(cert["queries"])]:
            raise ValueError("unexpected certificate check")
    if stats["stop"]=="proved":
        if len(cert["queries"])!=3 or any(q["answer"]!="unsat" for q in cert["queries"]):
            raise ValueError("incomplete certificate")
        if r["status"]=="PROVED" and (ctx["candidate"]!=digest(r["certificate"]) or "rules" not in r):
            raise ValueError("certificate or rule-check mismatch")


def queries(steps):
    return [q for step in steps for q in step["queries"]]


def total(records,key):
    return round(sum(v.get(key,0) for v in records),4)


def rounds(r):
    for i,step in enumerate(r.get("context",{}).get("steps",[]),1):
        qs = step["queries"]
        row = dict(trial=r["trial"],cpu=r["cpu"],mode=r["mode"],i=i,regions=step["regions"],
                   left=step["left"],encode=step.get("encode",""),extract=step.get("extract",""),
                   join=step.get("join",""))
        for k in KINDS:
            q = next((q for q in qs if q["kind"]==k),{})
            for f in ("answer","left","ms","smt"):
                row[k+"_"+f] = q.get(f,"")
        yield row


def timing(r):
    out = {k:r[k] for k in ("trial","cpu","mode","status","elapsed_ms","cpu_ms","import_ms")}
    if r["mode"]=="plain":
        return out
    c = r["context"]
    steps,cert,s,meta = c["steps"],c["cert"],c["stats"],c["meta"]
    qs = queries(steps)
    checks = cert.get("queries",[])
    trans = [q["ms"] for q in qs if q["kind"]=="step"]
    # Witness and certificate check times already include Solver.check.
    out.update(early_rounds=r["ice"]["rounds"],ranked_rounds=r["ranked"]["rounds"],
               ranked_ms=r["ranked"]["elapsed_ms"],seed_regions=meta["seed_regions"],
               history=c["history"],seed=c["seed"],path=c["path"],candidate=c["candidate"],
               context_ms=s["elapsed_ms"],context_cpu=meta["cpu_ms"],rounds=s["rounds"],
               regions=s["regions"],stop=s["stop"],refinement_stop=s.get("refinement_stop",""),
               interrupted=c["error"],end_remaining=meta["end_ms"],
               initial=meta["start_ms"],ceiling=meta["ceiling_ms"],unused=meta["unused_ms"],
               before_check=meta.get("before_check_ms",""),grant=s.get("grant_ms",0),
               encode=total(steps,"encode"),update=round(total(steps,"extract")+total(steps,"join"),4),
               search_smt_inner=total(qs,"smt"),step_max=max(trans,default=0),
               cert_left=cert.get("left",""),cert_ms=cert.get("ms",""),cert_end=cert.get("remaining",""),
               cert_chars=cert.get("chars",""),hits=cert.get("hits",""),misses=cert.get("misses",""),
               cert_smt=total(checks,"ms") if checks else "",cert_smt_inner=total(checks,"smt") if checks else "",
               first_check_left=checks[0]["left"] if checks else "",rules=r.get("rules",{}).get("ms",""))
    for k in ("syntax","parse","rebuild","rename"):
        out[k] = cert.get(k,"")
    for k in KINDS:
        group = [q for q in qs if q["kind"]==k]
        out[k],out[k+"_count"] = total(group,"ms"),len(group)
    for k in CERT:
        check = next((q for q in checks if q["kind"]==k),{})
        out[k] = check.get("ms","")
        out[k+"_left"] = check.get("left","")
    return out


def numbers(group,key):
    return [r[key] for r in group if r[key]!=""]


def middle(group,key):
    values = numbers(group,key)
    return f"{median(values):.2f}" if values else "—"


def stop_reason(row):
    # contexts.refine also reports "round limit" when progress.record stops early.
    return row["interrupted"] or row["refinement_stop"] or row["stop"]


def window_cost(steps):
    """One mean per run. Some initialization rounds have no induction check."""
    induction = [q for q in queries(steps) if q["kind"]=="step"]
    return dict(regions=mean(s["regions"] for s in steps),
                encode=mean(s["encode"] for s in steps if "encode" in s),
                step=mean(q["ms"] for q in induction) if induction else "",
                inner=mean(q["smt"] for q in induction) if induction else "")


def render(cfg,data,rows):
    groups = {m:[r for r in data if r["mode"]==m] for m in run.MODES}
    trace = groups["trace"]
    out = [f'# NetBSD_loop_int.c · {len(cfg["cpus"])} 个并发槽', "",
           "[逐次数据](trials.csv) · [逐轮记录](rounds.csv) · [原始日志](raw.jsonl.gz) · [实验配置](settings.json)", "",
           f'冻结 D（`{run.COMMIT[:7]}`），每次 10 秒、1 GiB。每个槽轮换四种条件，每种重复 {run.REPEATS} 次。'
           "只运行一个开发输入。干预仅在独立诊断进程生效。以下时间单位为毫秒。", "",
           line("条件","获证","超时","其他未决","端到端中位","端到端均值","CPU 中位","上下文中位","证书中位"),
           line("---",*(["---:"]*8))]
    for mode,g in groups.items():
        counts = Counter(r["status"] for r in g)
        out.append(line(NAMES[mode],f'{counts["PROVED"]}/{len(g)}',counts["TIMEOUT"],counts["UNKNOWN"],
                        middle(g,"elapsed_ms"),f'{mean(numbers(g,"elapsed_ms")):.2f}',middle(g,"cpu_ms"),
                        middle(g,"context_ms") if mode!="plain" else "—",
                        middle(g,"cert_ms") if mode!="plain" else "—"))
    out += ["","原版 D 无探针。D 分段计时仅添加观测。提高证书预留组在候选闭合后请求至少 1,000 ms，"
            "仍受原上下文续时上界限制。缓存组只复用同一次证书转换中的重复 Z3 子表达式，保留 D 的 500 ms 预留。",
            "","## D 分段计时的退出位置","",
            line("结果","位置","次数","轮数","起始可用上限","进入证书时剩余","首次核验前剩余","上下文退出时剩余","未分配的续时余量"),
            line("---","---",*(["---:"]*7))]
    for status in ("PROVED","TIMEOUT","UNKNOWN"):
        for reached in (False,True):
            g = [r for r in trace if r["status"]==status and (r["cert_ms"]!="")==reached]
            if g:
                out.append(line(status,"已进证书" if reached else "未进证书",len(g),*(middle(g,k) for k in
                    ("rounds","ceiling","cert_left","first_check_left","end_remaining","unused"))))
    out += ["","各项取组内中位数。起始可用上限是进入上下文时距最晚允许截止的时长。负数表示观察时已经过期。"
            "未分配的续时余量为策略允许的最晚截止时间减实际分配的截止时间。",
            "","## 三组的中断点","",line("条件","位置","次数"),line("---","---","---:")]
    for mode in run.MODES[1:]:
        stops = Counter(stop_reason(r) for r in groups[mode])
        for k,v in sorted(stops.items()):
            out.append(line(NAMES[mode],k,v))
    out += ["","cert_init、cert_step、cert_exit 分别表示在内部证书的初始、归纳、退出条件检查处中断。"
            "若进入时已经过期，可能尚未调用 Z3。insufficient time 表示调度器预计剩余时间不足以继续，time 表示已到截止时间。","",
            "## D 分段计时的耗时分布","",
            line("环节","有记录次数","中位","P95","最大"),line("---",*(["---:"]*4))]
    for k,label in LABEL.items():
        vals = numbers(trace,k)
        if vals:
            out.append(line(label,len(vals),*(f"{v:.2f}" for v in (median(vals),percentile(vals,.95),max(vals)))))
    out += ["","按一次输入运行合计每个环节。P95 取最近秩。上下文包含内部证书处理，证书处理包含转换、解析、重建及三项检查。"
            "只统计实际进入的阶段，包含被中断时已经消耗的时间。原始规则核验在上下文之后。","",
            "## 逐轮耗时变化","",
            line("轮次","进入区间的运行数","区域数","构造 / 轮","归纳 / 次","其中 Solver.check / 次"),
            line("---",*(["---:"]*5))]
    for lo,hi in ((1,64),(65,128),(129,192),(193,224),(225,512)):
        windows = [r["context"]["steps"][lo-1:hi] for r in rows if r["mode"]=="trace"]
        g = [window_cost(w) for w in windows if w]
        if g:
            out.append(line(f"{lo}–{hi}" if hi<512 else "225 起",len(g),
                            *(middle(g,k) for k in ("regions","encode","step","inner"))))
    out += ["","对 D 分段计时组，先取每次运行在该区间内的均值，再取各次均值的中位数。"
            "只包含实际走到相应轮次的运行，最后一段可能提前结束。Solver.check 已包含在归纳耗时内。","",
            "## 证书转换和验证","",
            line("条件","获证 / 进入证书","语法树转换","重建公式","检查合计","获证样本检查合计","首次检查前已过期","证书结束余量"),
            line("---",*(["---:"]*7))]
    for mode in run.MODES[1:]:
        g = [v for v in groups[mode] if v["cert_ms"]!=""]
        proved = [v for v in g if v["status"]=="PROVED"]
        out.append(line(NAMES[mode],f"{len(proved)}/{len(g)}",middle(g,"syntax"),middle(g,"rebuild"),
                        middle(g,"cert_smt"),middle(proved,"cert_smt"),
                        sum(v<=0 for v in numbers(g,"first_check_left")),middle(g,"cert_end")))
    out += ["","上述时间为中位数。检查合计为已进入的证书查询耗时，失败运行可能只启动了第一项。"
            "完整阶段开销请同时参考获证样本。","",
            "## 搜索路径","",
            line("条件","初始历史数","区域种子数","样本路径数","候选文本数","轮数范围","单次归纳查询最慢"),
            line("---",*(["---:"]*6))]
    for mode in run.MODES[1:]:
        g = groups[mode]
        out.append(line(NAMES[mode],*(len(set(numbers(g,k))) for k in ("history","seed","path","candidate")),
                        f'{min(numbers(g,"rounds"))}–{max(numbers(g,"rounds"))}',f'{max(numbers(g,"step_max")):.2f}'))
    out += ["","按记录的内容指纹计数。文本顺序不同可能对应相同语义。获证须通过原始 Horn 规则核验。"]
    return "\n".join(out)+"\n"


def outputs(cfg, rows):
    validate(cfg,rows)
    data = [timing(r) for r in rows]
    fields = tuple(dict.fromkeys(k for r in data for k in r))
    seq = [step for r in rows for step in rounds(r)]
    return {"trials.csv":old.csv_text(fields,data), "rounds.csv":old.csv_text(tuple(seq[0]),seq),
            "RESULTS.md":render(cfg,data,rows)}


def manifest(folder):
    return "".join(f"{base.sha(folder/name)}  {name}\n" for name in FILES)


def load(folder, raw):
    cfg = json.loads((folder/"settings.json").read_text())
    if not raw and (folder/"SHA256SUMS").read_text()!=manifest(folder):
        raise ValueError("changed archive")
    if raw:
        content = (folder/"raw.jsonl").read_bytes()
    else:
        content = gzip.decompress((folder/"raw.jsonl.gz").read_bytes())
    rows = list(map(json.loads,content.splitlines()))
    return cfg,content,rows


def analyze(folder,dest=None):
    cfg,content,rows = load(folder,dest is not None)
    tables = outputs(cfg,rows)
    if dest:
        dest.mkdir(parents=True,exist_ok=True)
        if any(dest.iterdir()):
            raise ValueError("choose a fresh output directory")
        (dest/"settings.json").write_bytes((folder/"settings.json").read_bytes())
        (dest/"raw.jsonl.gz").write_bytes(gzip.compress(content,mtime=0))
        for name,value in tables.items():
            (dest/name).write_text(value,encoding="utf-8")
        (dest/"SHA256SUMS").write_text(manifest(dest))
    elif any((folder/name).read_text(encoding="utf-8")!=value for name,value in tables.items()):
        raise ValueError("table mismatch")
    print(len(rows),"runs",dict(Counter(r["status"] for r in rows)),flush=True)
    return rows


def replay(rows):
    proofs = [(False,r) for r in rows if r["status"]=="PROVED"]
    with pinned.package(commit=run.COMMIT,source_sha256=run.SOURCE) as package:
        count,_ = replay_one((run.TARGET,run.target(),proofs),package=package)
    if count != len(proofs):
        raise ValueError("missing replays")
    print("Replayed",count,"certificates on original rules")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--from-run",type=Path)
    parser.add_argument("--archive",type=Path,default=run.ARCHIVE)
    parser.add_argument("--replay",action="store_true")
    args = parser.parse_args()
    rows = []
    for name in ("standard","loaded"):
        if args.from_run:
            source = args.from_run if name=="standard" else args.from_run/name
            rows.extend(analyze(source,args.archive/name))
        else:
            rows.extend(analyze(args.archive/name))
    if args.replay:
        replay(rows)
