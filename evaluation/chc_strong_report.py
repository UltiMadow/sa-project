"""Rebuild all M10.1 development tables, optionally replaying E4/E5 and ICE-DT."""

import argparse
from collections import Counter, defaultdict
from concurrent.futures import ProcessPoolExecutor
import csv
from functools import partial
import io
import json
import math
from multiprocessing import get_context
from pathlib import Path
import shutil
from statistics import median, mean

from . import chc_strong as run, chc_strong_diagnosis as diag, chc_report as prior
from .chc_layers_report import line
from .chc_relation_cert_report import replay_task
from .chc_strong import E4, E5, ELD, PORT, METHODS, base, pinned
from .chc_strong_details import describe, depth_summary, event

RAW = ("config.json", "single.csv", "portfolio.csv", "probes.json", "profile.jsonl",
       "depth.jsonl", "team.jsonl", "memory.jsonl")
TABLES = ("comparison.csv", "failures.csv", "phases.csv", "errors.csv", "exceptions.csv",
          "RESULTS.md")
P, V = "PROVED", "VIOLATED"
NATIVE = ("spacer", "golem-spacer", "golem-imc", "golem-pdkind", "golem-split-tpa", ELD)
ORDER = (E5, E4, *NATIVE, "ice-dt", PORT)
NAMES = {E4:"LoopInv E4", E5:"LoopInv E5", "ice-dt":"ICE-DT", ELD:"Eldarica",
         "spacer":"Z3 Spacer", PORT:"Golem 组合（4 核）",
         "golem-spacer":"Golem Spacer", "golem-imc":"Golem IMC",
         "golem-pdkind":"Golem PD-Kind", "golem-split-tpa":"Golem split-TPA"}
SHAPES = {"mixed":"单关系布尔混合", "multi":"多关系", "integer":"单关系纯整数"}
CAUSE = {"reproved":"诊断获证", "time":"阶段时间不足", "rounds":"轮数上限",
         "conflict":"有限候选冲突", "choice":"选择失败", "repetition":"重复样本或候选",
         "certificate":"证书生成或核验", "final-check":"已有候选但未完成原规则核验",
         "stop":"提前停止或未形成候选", "limit":"缓存或规模上限",
         "incomplete":"末阶段记录不完整", "other":"其他"}
SEPARATE = {"bit":"补单个布尔位", "threshold":"现有轴补阈值", "axis":"补整数轴或差分",
            "split":"布尔分支加数值界", "same-point":"已出现相同抽象支持点",
            "unseparated":"上述模板均未分开"}


def manifest(root):
    return "".join(f"{base.sha(root/k)}  {k}\n" for k in RAW+TABLES)


def validate_config(cfg):
    expected = dict(frozen={E4:[run.old.COMMIT, run.old.SOURCE], E5:[run.COMMIT, run.SOURCE]},
                    dev=run.chc26.PARTITIONS["dev"], upstream=run.chc26.src.REVISION,
                    runner=base.sha(Path(run.__file__)), layers=base.sha(Path(run.layers.__file__)),
                    baseline=base.sha(Path(base.__file__)), methods=list(METHODS),
                    timeout_ms=base.LIMIT_MS, address_space_per_process=base.LIMIT_AS,
                    eld_sha=run.ELD_SHA, eldarica="2.3", ice_dt_rounds=base.ROUNDS)
    if any(cfg.get(k) != v for k,v in expected.items()):
        raise ValueError("wrong benchmark setup")
    cpus = cfg["cpus"]
    if len(cpus)<4 or sorted(set(cpus))!=cpus or min(cpus)<0:
        raise ValueError("invalid CPU configuration")
    return cpus


def validate_result(row, limit):
    ms = float(row["elapsed_ms"])
    if (not 0 < ms <= limit or not 0 <= float(row["cpu_ms"]) < math.inf
            or int(row["peak_kib"]) < 0 or row["status"] not in
            (P,V,"ERROR","UNKNOWN","UNSUPPORTED","TIMEOUT")
            or (row["status"] == "TIMEOUT" and ms != limit)):
        raise ValueError("invalid measurement")


def evidence(r):
    m = r["method"]
    if r["status"] not in (P,V):
        return
    expected = ("native-answer" if m=="spacer" else "eldarica-verifySolutions" if m==ELD
                else "golem-validated" if m.startswith("golem-") else None)
    if expected:
        if r["evidence"] != expected or r.get("certificate"):
            raise ValueError("unexpected native evidence")
    elif not r["certificate"] or (r["status"] == P and r["evidence"] != "rule-model") or (
            r["status"] == V and (m=="ice-dt" or r["evidence"] not in ("trace","segments"))):
        raise ValueError("missing solver certificate")


def main_data(root, cpus, info):
    data = {m:{} for m in METHODS}
    ids = {h:i for i,h in enumerate(sorted(info))}
    for filename, width in (("single.csv", 1), ("portfolio.csv", 4)):
        groups = {tuple(cpus[i:i+width]) for i in range(0, len(cpus)-width+1, width)}
        for r in prior.read_table(root/filename, run.FIELDS):
            h, method = r["sha256"], r["method"]
            if h not in ids or method not in data or h in data[method]:
                raise ValueError("unknown input or duplicate")
            methods = run.order(ids[h]) if width == 1 else (PORT,)
            if method not in methods or methods.index(method) != int(r["order"]):
                raise ValueError("method order mismatch")
            if tuple(map(int, r["cpus"].split(","))) not in groups:
                raise ValueError("CPU assignment mismatch")
            validate_result(r, base.LIMIT_MS)
            evidence(r)
            data[method][h] = r
    if any(rows.keys()!=info.keys() for rows in data.values()):
        raise ValueError("incomplete benchmark")
    for h in info:
        if len({data[m][h]["cpus"] for m in run.SINGLE}) != 1:
            raise ValueError("unpaired single-core run")
    return data


def memory_controls(root, cpus, info):
    expected = {(h,m,g) for h,m in diag.retry_inputs(root) for g in (1,2)}
    controls = {}
    allowed = cpus[8:12] if len(cpus)>=12 else cpus[:4]
    for record in (root/"memory.jsonl").read_text().splitlines():
        r = json.loads(record)
        h,m,g = key = r["sha256"], r["method"], r["gib"]
        if key not in expected or r["cpus"] not in [[c] for c in allowed]:
            raise ValueError("invalid native control")
        expected.remove(key)
        validate_result(r,base.LIMIT_MS)
        evidence(r)
        if prior.conflicts({1:r},info[h]["label"]):
            raise ValueError("native retry conflict "+h)
        controls[key] = r
    if expected:
        raise ValueError("missing native control")
    return controls


def load(root):
    csv.field_size_limit(1 << 24)
    cfg = json.loads((root/"config.json").read_text())
    cpus = validate_config(cfg)
    info, proofs, errors = diag.cohort()
    data = main_data(root, cpus, info)
    if diag.config(cfg) != json.loads((root/"probes.json").read_text()):
        raise ValueError("probe mismatch")
    probes = {}
    for name, groups, tasks in diag.schedule(cpus, info, proofs, errors):
        expected = {(h,m) for h,_,modes in tasks for m in modes}
        for record in (root/(name+".jsonl")).read_text().splitlines():
            r = json.loads(record)
            h, m = k = r["sha256"], r["mode"]
            if k not in expected or r["cpus"] not in groups:
                raise ValueError("unexpected diagnostic observation")
            expected.remove(k)
            limit = diag.LONG_MS if m in diag.DEEP else base.LIMIT_MS
            validate_result(r, limit)
            if r["limit_ms"] != limit:
                raise ValueError("wrong diagnostic budget")
            end = event(r, "end")
            if r["status"] != "TIMEOUT" and end.get("status") != r["status"]:
                raise ValueError("missing result")
            if m not in METHODS and not event(r, "loaded"):
                raise ValueError("probe failed to load")
            if r["status"] in (P,V):
                evidence(dict(end, method=m) if m in METHODS else
                         dict(method=E5, status=r["status"], certificate=end.get("certificate"),
                              evidence="rule-model" if r["status"] == P else "trace"))
            probes[k] = r
        if expected:
            raise ValueError("incomplete diagnostics")
    for h in proofs:
        if len({tuple(probes[h,m]["cpus"]) for m in diag.PROFILES}) != 1:
            raise ValueError("unpaired diagnostic runs")
    controls = memory_controls(root, cpus, info)
    for h, row in info.items():
        votes = [data[m][h] for m in METHODS] + [{"status":row[E5]}]
        votes.extend(v for (k,_),v in probes.items() if k==h)
        votes.extend(v for (k,_,_),v in controls.items() if k==h)
        if prior.conflicts(dict(enumerate(votes)), row["label"]):
            raise ValueError("conflicting verdict for "+h)
    return cfg, info, data, proofs, errors, probes


def replay(inputs, workers):
    _, _, data, _, _, probes = inputs
    decisions = defaultdict(list)
    for method in (E4, E5, "ice-dt"):
        for h,r in data[method].items():
            if r["status"] in (P,V):
                decisions[h].append(r)
    for (h,m), r in probes.items():
        if m not in METHODS and r["status"] in (P,V):
            end = event(r, "end")
            cert = end["certificate"]
            if not isinstance(cert, str):
                cert = json.dumps(cert)
            decisions[h].append(dict(status=r["status"], certificate=cert))
    # Import only the frozen checker in fresh spawned workers.
    with pinned.package(commit=run.old.COMMIT, source_sha256=run.old.SOURCE) as pkg, \
            ProcessPoolExecutor(workers, mp_context=get_context("spawn")) as pool:
        jobs = ((h,raw,decisions[h]) for h,raw in run.chc26.load_dev() if h in decisions)
        results = list(pool.map(partial(replay_task, package=pkg), jobs))
    n, models = map(sum, zip(*results))
    if n != sum(map(len, decisions.values())):
        raise ValueError("missing certificate replay")
    print("Replayed", n, "decisions including", models, "relation models", flush=True)


def header(h, info):
    return dict(sha256=h, **{k:info[h][k] for k in ("input","group","family","shape","label")},
                archived_E5=info[h][E5])


def comparison(info, data):
    for h in sorted(info):
        r = header(h, info)
        for m in ORDER:
            v = data[m][h]
            for k in ("status","elapsed_ms","cpu_ms","peak_kib"):
                r[m+("_"+k if k!="status" else "")] = v[k]
        yield r


def exceptions(info, data, controls):
    for m in ORDER:
        for h,r in sorted(data[m].items()):
            if r["status"] in ("ERROR","UNSUPPORTED"):
                item = dict(header(h,info), method=m, reason=r["reason"], detail=r["diagnostic"])
                for g in (1,2):
                    v = controls.get((h,m,g), {})
                    for col in ("status","reason","elapsed_ms","diagnostic"):
                        item[f"retry_{g}g_{col}"] = v.get(col)
                yield item


def phases(info, proofs, probes):
    for h in sorted(proofs):
        for mode in diag.PROFILES:
            obs = probes[h,mode]
            yield dict(header(h,info), mode=mode, status=obs["status"], **describe(obs,info[h]))


def failures(info, data, proofs, probes):
    for h in sorted(proofs):
        row = header(h,info)
        row.update({m:data[m][h]["status"] for m in ORDER})
        for mode in diag.PROFILES:
            v = probes[h,mode]
            row[mode] = v["status"]
            row[mode+"_cause"] = describe(v, info[h])["reason"]
        primary = describe(probes[h,"profile"], info[h])
        row.update({k:primary[k] for k in ("ice_stop","ice_rounds","ctx_stop","ctx_rounds",
                    "collision_separation","collision_example","pair_choice","pair_stop",
                    "loc_stop","loc_refinement_stop","local_choice","cert_error","tail_ms")})
        yield row


def rate(count, total):
    return f"{count}/{total} ({count/total:.2%})" if total else "—"


def mid(values, scale=1):
    xs = [float(v)/scale for v in values if v is not None and v!=""]
    return f"{median(xs):.2f}" if xs else "—"


def table(out, labels, rows):
    out.extend(["",line(*labels),line("---", *(["---:"]*(len(labels)-1)))])
    for row in rows:
        if len(row)!=len(labels):
            raise ValueError("table column count")
        out.append(line(*row))


def render(inputs, profiles, bugs, controls):
    cfg, info, data, proofs, errors, probes = inputs
    ids = set(info)
    safe = {h for h in ids if info[h]["label"] in ("sat_validated","sat")}
    checked = {h for h in safe if info[h]["label"]=="sat_validated"}
    unsafe = {h for h in ids if info[h]["label"]=="unsat"}
    weak = ids-safe-unsafe
    groups = Counter(r["group"] for r in info.values())
    pro = {m:{h for h,r in data[m].items() if r["status"]==P} for m in METHODS}
    vio = {m:{h for h,r in data[m].items() if r["status"]==V} for m in METHODS}
    done = {m:pro[m]|vio[m] for m in METHODS}
    archived = {h for h in ids if info[h][E5]==P}
    if (len(safe),len(checked),len(unsafe),len(weak),len(groups))!=(528,483,265,12,162):
        raise ValueError("reference set changed")
    out = ["# CHC-COMP 2026 LIA-Lin 开发集 · 强基线对照",
           "", "[逐题对照](comparison.csv) · [固定 105 项](failures.csv) · [分段诊断](phases.csv) · "
           "[两例漏检](errors.csv) · [异常](exceptions.csv) · [配置](config.json)",
           "", "## 1. 主测",
           "", f"按摘要排序，九个单核方法在同一个逻辑 CPU 上依次运行，起始顺序逐题轮换，"
           f"共 {len(cfg['cpus'])} 个槽。组合独立批次，每题四个逻辑 CPU。每题 10 秒墙钟，每进程 1 GiB 地址空间。"
           "计入启动、解析与方法自带核验。外部使用原生回答，Golem 加内部验证，Eldarica 启用解验证，"
           "LoopInv 与 ICE-DT 复核原始规则。ICE-DT 没有专门的证伪模块。仅评测开发集。",
           "", "证明分母为 483 项有验证记录和 45 项投票安全，检错分母为 265 项投票错误。"
           "总解决率和 162 组等权解决率还包含 12 项弱参考。组内先求解决率再等权平均。"]
    rows = []
    for m in ORDER:
        counts = Counter(r["status"] for r in data[m].values())
        group = Counter(info[h]["group"] for h in done[m])
        macro = mean(group[g]/n for g,n in groups.items())
        rows.append((NAMES[m], rate(len(pro[m]&safe),528),len(pro[m]&checked),
                     rate(len(vio[m]&unsafe),265) if m!="ice-dt" else "—",
                     len(done[m]&weak),rate(len(done[m]),805),f"{macro:.2%}",
                     counts["TIMEOUT"],counts["UNKNOWN"],counts["ERROR"]+counts["UNSUPPORTED"]))
    table(out,("方法","证明","验证子集 /483","检错","弱参考判定","总解决","组均值","超时","未知","异常"), rows)
    out.extend(["","## 2. 开销",
                "", "PAR-2 对未决计 20 秒。CPU 秒合计子进程。RSS 是 wait4 返回的进程峰值的最大值，"
                "多进程组合未测同一时刻的总驻留量。1 秒列按已运行的 10 秒记录截取。"])
    rows = []
    for m in ORDER:
        d = data[m]
        wall = {h:float(r["elapsed_ms"])/1000 for h,r in d.items()}
        rows.append((NAMES[m],f"{sum(wall.values()):.2f}",
                     f"{sum(float(r['cpu_ms']) for r in d.values())/1000:.2f}",
                     f"{mean(t if h in done[m] else 20 for h,t in wall.items()):.3f}",
                     mid(float(d[h]["elapsed_ms"]) for h in pro[m]),
                     mid(float(d[h]["elapsed_ms"]) for h in vio[m]),
                     sum(wall[h]<=1 for h in done[m]),
                     f"{max(int(r['peak_kib']) for r in d.values())/1024:.1f}"))
    table(out,("方法","墙钟 s","CPU s","PAR-2 s","获证中位 ms","检错中位 ms","1 秒内","RSS MiB"), rows)
    out.extend(["","每行只比较该方法与本轮 E5 共同解决的题。中位数取进程墙钟时间。"])
    rows = []
    for m in ORDER[1:]:
        common = done[m]&done[E5]
        rows.append((NAMES[m],len(common),
                     *(mid(data[k][h]["elapsed_ms"] for h in common & subset)
                       for subset in (safe,unsafe) for k in (E5,m))))
    table(out, ("对照","共同解决","E5 证明 ms","对照证明 ms","E5 检错 ms","对照检错 ms"),rows)
    if controls:
        out.extend(["","### 原生单核异常复测","",
                    "只复测单核异常。仍限 10 秒，按对轮换 1 和 2 GiB 地址空间。Eldarica 同时按比例调整"
                    "堆和预留大小。复测负载比主测低，结果只作诊断，主测成绩不变。"])
        rows = []
        for m in NATIVE:
            for g in (1,2):
                counts = Counter(r["status"] for (h,n,k),r in controls.items() if n==m and g==k)
                if counts:
                    rows.append((NAMES[m], g, sum(counts.values()), counts[P], counts[V],
                                 counts["ERROR"], counts["TIMEOUT"], counts["UNKNOWN"]))
        table(out,("方法","GiB","项数","获证","检错","异常","超时","未知"), rows)
    out.extend(["","## 3. 集合差异","", "主行是本次同批 E5。仅 E5 与仅对照按同一摘要两两比较。"
                "最后的并集是离线覆盖上界，不是可执行的方法。"])
    rows = []
    for m, heading, ps, vs in [(m,NAMES[m],pro[m],vio[m]) for m in ORDER[1:]] + [
            ("prior","上轮 E5",archived,unsafe-errors),
            ("union","六个单核原生方法并集",set.union(*(pro[m] for m in NATIVE)),
             set.union(*(vio[m] for m in NATIVE)))]:
        rows.append((heading,len(pro[E5]&ps),len(pro[E5]-ps),len(ps-pro[E5]),
                     len(vio[E5]&vs),len(vio[E5]-vs),len(vs-vio[E5])))
    table(out, ("对照","共同证明","仅 E5 证明","仅对照证明","共同检错","仅 E5 检错","仅对照检错"), rows)
    out.extend(["", "### 本轮 E5 与冻结归档变化",""])
    changes = [(info[h]["input"],info[h][E5],data[E5][h]["status"],data[E4][h]["status"])
               for h in sorted(ids) if data[E5][h]["status"]!=info[h][E5]]
    if changes:
        table(out,("输入","归档 E5","本轮 E5","本轮 E4"),changes)
    else:
        out.append("没有判定变化。")
    out.extend(["","## 4. 固定的 105 个未证明程序",
                "", "按归档 E5 确定，主测重新证明的项目仍保留。下表含 71 项有验证记录和 34 项投票安全。"])
    shapes = {s:{h for h in proofs if info[h]["shape"]==s} for s in SHAPES}
    core = pro["spacer"]|pro["golem-spacer"]
    more = set.union(*(pro[m] for m in NATIVE))
    ext = more|pro[PORT]
    rows = []
    for name, ps in [(NAMES[m], pro[m]) for m in ORDER]+[
            ("两种 Spacer 并集",core),("六个单核原生方法并集",more),("加组合版",ext)]:
        rows.append((name, *(len(ps & keys) for keys in shapes.values()), len(ps&proofs),
                     len(ps&proofs&checked),len((ps&proofs)-core)))
    table(out,("方法","布尔混合 /69","多关系 /25","纯整数 /11","总计 /105","验证子集 /71","两种 Spacer 之外"), rows)
    out.extend(["", "### 互补性","",
                "前四个覆盖列按从左到右首次覆盖计数，最后一列表示所有原生外部方法均未证明。"])
    others = set.union(*(pro[m] for m in NATIVE if m!=ELD))
    sets = [core, others-core, pro[ELD]-others, pro[PORT]-more, proofs-ext]
    table(out,("结构","两种 Spacer","增加三个 Golem 引擎","再加 Eldarica","再加组合","仍未覆盖"),
          [(SHAPES.get(s,"总计"), *(len(g&part) for part in sets)) for s,g in
           [*shapes.items(), ("total",proofs)]])

    rows = []
    for m in (*NATIVE,PORT):
        other = set.union(*(pro[n] for n in (*NATIVE,PORT) if m!=n))
        rows.append((NAMES[m], len((pro[m]&proofs)-core),
                     len((pro[m]&proofs)-other), len((pro[m]&proofs)-pro[E5])))
    table(out, ("原生方法","两种 Spacer 外","该方法独有（原生方法间）","本轮 E5 仍未证明"), rows)
    out.extend(["","## 5. 末段瓶颈和预算对照","",
                "独立于主测的三次诊断使用同一逻辑 CPU 和 10 秒总预算。默认和重复配置相同，"
                "扩时仅提高位置、布尔上下文和析取阶段可用的内部时间，保留原有全局截止时间、"
                "轮数限制、候选与核验。首次获证数与复测分开，不覆盖原始判定。"])
    rows = []
    for title, g in [*shapes.items(), ("all", proofs)]:
        sets = [{h for h in g if probes[h,m]["status"]==P} for m in diag.PROFILES]
        a,b,c = sets
        rows.append((SHAPES.get(title,"总计"), len(g), len(pro[E5]&g), len(a), len(b), len(c),
                     len(c-a-b), len(a&b-c), len(a^b)))
    table(out, ("结构","数量","主测","默认","重复","扩时","仅扩时","两次默认成功但扩时失败","两次默认不同"),rows)
    primary = [p for p in profiles if p["mode"]=="profile"]
    out.extend(["","多关系按位置搜索末态，单关系按最终析取搜索末态，每例只计一类。"
                "有限候选冲突指最后候选库的蕴含闭包不能排除全部负样本，选择失败表示闭包通过但受限构造未完成。"
                "阶段时间不足本身不说明表达能力不足。"])
    rows = []
    for cause,label in CAUSE.items():
        cases = {p["sha256"] for p in primary if p["reason"]==cause}
        if cases:
            rows.append((label, *(len(cases & g) for g in shapes.values()), len(cases), len(cases&ext)))
    table(out,("默认诊断","布尔混合","多关系","纯整数","合计","外部已证"),rows)
    out.extend(["","各阶段分别取有记录的中位数，单位 ms。上下文属于析取阶段，阶段时间不可直接相加。"
                "末段为调用最终错误搜索到进程结束的时间，包含调用后的其他开销。"])
    rows = []
    for s in SHAPES:
        bucket = [p for p in primary if p["shape"]==s]
        rows.append((SHAPES[s],*(mid(p[k] for p in bucket) for k in
                              ("load_ms","ice_ms","ctx_elapsed_ms","loc_elapsed_ms","pair_elapsed_ms")),
                     sum(p["tail_ms"] is not None for p in bucket),mid(p["tail_ms"] for p in bucket)))
    table(out,("结构","导入","首轮 ICE","布尔上下文","位置","析取","进入末段","末段"),rows)

    out.extend(["","进一步拆开选择时间和实际 Z3 检查时间。每项先累计，再对进入该子阶段的程序取中位 ms。"
                "上下文的 Z3 检查单列。选择器计时与 Z3 计时可能重叠。"])
    rows = []
    for shape in SHAPES:
        subset = [p for p in primary if p["shape"]==shape]
        for key,label in (("first_smt_ms","初轮及重试的 SMT 检查"),
                          ("context_smt_ms","上下文 SMT 检查"),
                          ("disjunction_smt_ms","其余析取阶段 SMT 检查"),
                          ("guard_select_ms","守卫候选选择"),
                          ("pair_select_ms","扩展析取选择"),
                          ("backward_ms","反向推理"), ("mask_select_ms","掩码候选选择"),
                          ("local_total_ms","局部析取选择"), ("edge_query_ms","位置反例查询")):
            values = [p[key] for p in subset if p[key] is not None]
            if values:
                rows.append((SHAPES[shape],label,len(values),mid(values)))
    table(out,("结构","阶段","有记录","中位 ms"),rows)
    out.extend(["","### 布尔上下文","", "该阶段独立于上表的最终停止原因。"
                "坏点可能是抽象引入的不可达状态，不能用它直接检错。"])
    mixed = [p for p in primary if p["shape"]=="mixed"]
    stops = sorted({p["ctx_stop"] or "未进入或未记录" for p in mixed})
    rows = []
    for stop in stops:
        bucket = [p for p in mixed if (p["ctx_stop"] or "未进入或未记录")==stop]
        rows.append((stop,len(bucket),mid(p["ctx_rounds"] for p in bucket),
                     mid(p["ctx_elapsed_ms"] for p in bucket),
                     sum(p["sha256"] in ext for p in bucket)))
    table(out, ("停止原因","程序","轮数中位","中位 ms","外部已证"),rows)
    collisions = [p for p in mixed if p["collision_separation"]]
    out.extend(["",f"取得 {len(collisions)} 项坏点和同一上下文中的抽象支持点。固定检查顺序，"
                "一项只归入首个可行类别。支持点可能来自抽象后继。能在样本上分开不保证可达性或归纳性。"])
    table(out, ("区分手段","程序","外部已证"),
          [(title,sum(p["collision_separation"]==k for p in collisions),
            sum(p["collision_separation"]==k and p["sha256"] in ext for p in collisions))
           for k,title in SEPARATE.items()])
    out.extend(["","## 6. 两个原始漏检","",
                "单列 10 秒跟踪和 120 秒专项。深度列是同一诊断进程中，从内部计时起截至各时点已完成的"
                "连续无解前缀的最大深度。重复表示不同的普通 BMC 展开曾到达相同深度。"
                "横线表示未观察到该数据。外部方法无深度日志。"])
    rows = []
    for row in bugs:
        rows.append((row["family"], NAMES.get(row["mode"], row["mode"]), row["limit_ms"]//1000,
                     row["status"],f"{row['elapsed_ms']/1000:.3f}",row["searches"],row["repeated"],
                     *("—" if row[k] is None else row[k] for k in
                       ("unsat_10s","unsat_30s","unsat_60s","unsat_120s","first_sat"))))
    table(out, ("程序","诊断","上限 s","结果","耗时 s","展开次数","重复深度","10s","30s","60s","120s","首个 SAT"), rows)
    return "\n".join(out)+"\n"


def csv_text(rows, fields=()):
    buf = io.StringIO(newline="")
    rows = list(rows)
    writer = csv.DictWriter(buf, fieldnames=tuple(rows[0]) if rows else fields, lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)
    return buf.getvalue()


def analyze(root, dest=None, workers=0):
    if not dest and manifest(root)!=(root/"SHA256SUMS").read_text():
        raise ValueError("archive checksum mismatch")
    inputs = load(root)
    cfg, info, data, proofs, errors, probes = inputs
    controls = memory_controls(root, cfg["cpus"], info)
    profiles = list(phases(info, proofs, probes))
    bugs = [dict(header(h,info), **depth_summary(probes[h,m]))
            for h in sorted(errors) for m in ("error", *diag.DEEP)]
    tables = {"comparison.csv":csv_text(comparison(info,data)),
              "failures.csv":csv_text(failures(info,data,proofs,probes)),
              "phases.csv":csv_text(profiles),
              "errors.csv":csv_text(bugs),
              "exceptions.csv":csv_text(exceptions(info,data,controls), (*header(next(iter(info)),info),
                                                              "method","reason","detail")),
              "RESULTS.md":render(inputs, profiles, bugs, controls)}
    if workers:
        replay(inputs, workers)
    if dest:
        dest.mkdir(parents=True, exist_ok=True)
        if any(dest.iterdir()):
            raise ValueError("new destination required")
        for name in RAW:
            shutil.copyfile(root/name,dest/name)
        for name, content in tables.items():
            (dest/name).write_text(content, encoding="utf-8")
        (dest/"SHA256SUMS").write_text(manifest(dest))
    elif any((root/name).read_text(encoding="utf-8") != s for name,s in tables.items()):
        raise ValueError("regenerated tables differ")
    print("Verified", len(info)*len(data), "runs,", len(profiles),
          "proof probes and", len(bugs), "error probes")
    return inputs


if __name__=="__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--from-run", type=Path)
    parser.add_argument("--archive", type=Path, default=run.ARCHIVE)
    parser.add_argument("--workers", type=int, default=0)
    args = parser.parse_args()
    analyze(args.from_run or args.archive, args.archive if args.from_run else None, args.workers)
