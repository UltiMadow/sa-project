"""Audit ICE seeds, replay concrete joins, and report matched gains and losses."""

from __future__ import annotations

import argparse
import csv
import json
import math
from collections import Counter
from pathlib import Path
from statistics import median

import z3

from loopinv import m41
from loopinv.challenge import verify_proof
from loopinv.depth import DEPTH_MODES, RELATION_MODES, SCHEDULED_MODES, predict_gaps, progress_forms
from loopinv.graph import CounterexampleGraph
from loopinv.guided import GUIDE_FRACTION, MAX_ENDPOINTS
from loopinv.history import Snapshot
from loopinv.suites import dump
from loopinv.trace import check_trace
from . import guidance as exp
from . import history_run as ice
from . import reachability, synthetic
from .relation_audit import audit_plan, relation_metrics
from .acceleration_audit import report_acceleration, validate_acceleration

TITLES = {"synthetic": "Synthetic-Falsification", "deep": "Synthetic-Deep-Reachability",
          "aeval": "AE-VAL Multi-Phase / AE-VAL Unsafe"}


def references():
    for suite in TITLES:
        values = (synthetic.load_cases("dev", references=True) if suite == "synthetic" else
                  reachability.load(suite, "references.json"))
        for name, ref in values.items():
            yield f"{suite}/{name}", (ref if isinstance(ref, str) else
                                      "PROVED" if "invariant" in ref else "VIOLATED")


def validate_prediction(loop, graph, row, strategy=None, counts=None):
    """Check the archived depth schedule and refute wrong step sizes on the original SMT relation."""
    starts, ends = graph.endpoints(loop, "bidirectional", MAX_ENDPOINTS, 2**63-2)
    forms = progress_forms(loop) if starts and ends else ()
    if strategy in RELATION_MODES:
        gaps = audit_plan(loop, graph, forms, starts, ends, 2**63-2, MAX_ENDPOINTS, strategy, row, counts)
    else:
        gaps = predict_gaps(forms, graph, starts, ends, 2**63-2)
    if (json.loads(row["progress"]) != json.loads(json.dumps(forms))
            or json.loads(row["predicted_gaps"]) != gaps
            or (int(row["starts"]), int(row["ends"])) != (len(starts), len(ends))):
        raise ValueError("invalid depth prediction")
    checked, unsat = int(row["guided_queries"]), int(row["guided_unsat"])
    if not 0 <= unsat <= checked <= len(gaps) or checked-unsat > 1:
        raise ValueError("invalid number of depth checks")
    for coefficients, step in forms:
        delta = sum(c * (y-x) for c, x, y in zip(coefficients, loop.state, loop.next_state, strict=True))
        solver = z3.Solver()
        solver.set(timeout=2000)
        solver.add(loop.guard, loop.transition, delta != step)
        if solver.check() != z3.unsat:
            raise ValueError("unverified progress equation")
    return gaps


def validate_join(loop, graph, strategy, row):
    trace = json.loads(row["trace"])
    check_trace(loop, trace)
    states = [tuple(p) for p in trace["states"]]
    depth = trace["depth"]
    a, k, b = (int(row[key]) for key in ("prefix", "gap", "suffix"))
    if depth != int(row["depth"]) or min(a, k, b) < 0 or a+k+b != depth:
        raise ValueError("incorrect segment lengths")
    if row["via"] == "guided":
        rank = json.loads(row["predicted_gaps"]).index(k) if strategy in SCHEDULED_MODES else k
        if (trace["source"] != strategy or int(row["guided_unsat"]) != rank
                or int(row["guided_queries"]) != rank+1 or int(row["plain_queries"])):
            raise ValueError("invalid guided search record")
        starts, ends = graph.endpoints(loop, strategy, MAX_ENDPOINTS, 2**63-2)
        if strategy in RELATION_MODES:
            matches = [p for p in json.loads(row["relations"])["pairs"]
                       if p["gap"] == k and tuple(p["start"]) == states[a] and tuple(p["end"]) == states[a+k]]
            if not matches:
                raise ValueError("join outside the retained endpoint pairs")
            starts, ends = graph.forward, graph.backward
            for i, step in matches[0]["slopes"]:
                if any(states[j+1][i]-states[j][i] != step for j in range(a, a+k)):
                    raise ValueError("join violates forced step")
        if strategy in ("prefix", "bidirectional", *SCHEDULED_MODES):
            if states[a] not in starts or graph.prefix(states[a]) != states[:a+1]:
                raise ValueError("prefix does not match the snapshot")
        elif a:
            raise ValueError("unexpected prefix")
        if strategy in ("suffix", "bidirectional", *SCHEDULED_MODES):
            if states[a+k] not in ends or graph.suffix(states[a+k]) != states[a+k:]:
                raise ValueError("suffix does not match the snapshot")
        elif b:
            raise ValueError("unexpected suffix")
    elif row["via"] == ("plain" if strategy == "plain" else "fallback"):
        if (a or b or trace["source"] != "bmc" or int(row["last_unsat"]) != depth-1
                or int(row["plain_queries"]) != depth+1):
            raise ValueError("incorrect fallback evidence")
    else:
        raise ValueError("missing search provenance")


def audit(root):
    cfg = json.loads((root / "config.json").read_text())
    names = cfg["profiles"]
    source = root if names == exp.NAMES else exp.HISTORIES
    if (cfg["csv_sha256"] != m41.digest(root / "results.csv")
            or names not in (exp.NAMES, exp.DEPTH_NAMES, exp.RELATION_NAMES, exp.ACCEL_NAMES)
            or (names == exp.ACCEL_NAMES and cfg.get("acceleration") != exp.ACCEL_CONFIG)
            or cfg["collection_sha256"] != m41.digest(source / "collection.json")
            or cfg["budget_ms"] != ice.TOTAL_MS or cfg["max_endpoints"] != MAX_ENDPOINTS
            or cfg["guide_fraction"] != GUIDE_FRACTION):
        raise ValueError("changed guidance archive")
    csv.field_size_limit(64 * 1024**2)
    with (root / "results.csv").open(encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    lookup = {(r["suite"]+"/"+r["case"], r["profile"]): r for r in rows}
    histories = exp.load_histories(source)
    if len(rows) != len(lookup) or len(rows) != len(histories)*len(names):
        raise ValueError("missing or duplicate run")
    counts = Counter()
    refs = dict(references())
    groups = []
    for case in ice.inputs():
        key = case["suite"] + "/" + case["name"]
        loop = reachability.parse(case["spec"])
        first = histories[key]
        group = dict(key=key, suite=case["suite"], expected=refs[key], ice=first["status"], graph={})
        if first["status"] not in ("UNKNOWN", "ERROR", refs[key]):
            raise ValueError(f"contradictory ICE result: {key}")
        if first["status"] != "ERROR":
            snap = Snapshot.load(loop, first["snapshot"])
            snap.validate(loop)
            counts["examples"] += len(snap.examples)
            counts["snapshots"] += 1
            graph = CounterexampleGraph(snap.examples)
            group["graph"] = graph.statistics()
            if first["status"] == "PROVED":
                verify_proof(loop, first["invariant"])
                counts["proofs"] += 1
            if first["status"] == "VIOLATED":
                check_trace(loop, first["trace"])
                counts["ice_traces"] += 1
        for strategy, method in names.items():
            r = lookup.pop((key, method))
            if r["status"] not in ("UNKNOWN", "ERROR", refs[key]):
                raise ValueError(f"conflicting decision: {key} {method}")
            if r["status"] != "ERROR":
                total = float(r["elapsed_ms"])
                if (not math.isfinite(total) or total < 0 or float(r["ice_ms"]) != first["elapsed_ms"]
                        or abs(total - float(r["ice_ms"]) - float(r["search_ms"] or 0)) > .002
                        or (r["status"] != "UNKNOWN" and total > ice.TOTAL_MS)):
                    raise ValueError("inconsistent timing")
            if first["status"] != "UNKNOWN":
                if r["via"] != "ice" or r["status"] != first["status"] or r["trace"]:
                    raise ValueError("attempt to credit a common ICE result to guidance")
            elif r["status"] != "ERROR":
                acceleration_queries = 0
                actual = strategy
                if strategy in exp.ACCEL_MODES:
                    meta = validate_acceleration(loop, graph, strategy, r)
                    acceleration_queries = meta["queries"]
                    if r["via"] != "accelerated":
                        actual = "relation"
                elif r["via"] == "accelerated" or r.get("acceleration"):
                    raise ValueError("unexpected acceleration result")
                if acceleration_queries+int(r["guided_queries"])+int(r["plain_queries"]) != int(r["queries"]):
                    raise ValueError("query count mismatch")
                if actual in SCHEDULED_MODES and r["via"] != "graph":
                    gaps = validate_prediction(loop, graph, r, actual, counts)
                    counts["predictions"] += bool(gaps)
                    counts["progress_checks"] += len(json.loads(r["progress"]))
                if r["status"] == "VIOLATED":
                    if r["via"] == "accelerated":
                        counts["segmented"] += 1
                    elif r["via"] == "graph":
                        trace = json.loads(r["trace"])
                        check_trace(loop, trace)
                        if (trace["source"] != "ice-graph"
                                or graph.complete() != list(map(tuple, trace["states"]))):
                            raise ValueError("mismatched graph hit")
                    else:
                        validate_join(loop, graph, actual, r)
                    counts["completion_traces"] += 1
                elif r["status"] != "UNKNOWN" or r["trace"] or r["via"] != "none":
                    raise ValueError("unexpected evidence from completion")
            group[strategy] = r
        groups.append(group)
    if lookup:
        raise ValueError("unexpected measurements")
    return groups, counts, cfg


def metrics(cases, method):
    rows = [c[method] for c in cases]
    decision = Counter(r["status"] for r in rows)
    via = Counter(r["via"] for r in rows)
    active = [r for r in rows if r["via"] not in ("ice", "error")]
    guided = [r for r in rows if r["via"] == "guided"]
    lengths = [int(r["prefix"])+int(r["suffix"]) for r in guided]
    gain, loss = [], []
    for c in cases:
        plain, current = (c[m]["status"] == "VIOLATED" for m in ("plain", method))
        if plain != current:
            (loss if plain else gain).append(c["key"])
    times = sorted(float(r["elapsed_ms"]) for r in rows if r["elapsed_ms"])
    return dict(proved=decision["PROVED"], violated=decision["VIOLATED"],
                unknown=decision["UNKNOWN"], errors=decision["ERROR"], via=dict(via),
                gains=gain, losses=loss, seconds=round(sum(times)/1000, 3),
                median_ms=round(median(times), 3), p95_ms=times[math.ceil(.95*len(times))-1],
                guide_seconds=round(sum(float(r["guided_ms"]) for r in active)/1000, 3),
                search_seconds=round(sum(float(r["search_ms"]) for r in active)/1000, 3),
                positive_reuse=sum(n > 0 for n in lengths), reused_steps=sum(lengths),
                joined_steps=sum(int(r["gap"]) for r in guided),
                guided_queries=sum(int(r["guided_queries"]) for r in active),
                plain_queries=sum(int(r["plain_queries"]) for r in active),
                stops=dict(Counter(r["guide_stop"] for r in active if r["guide_stop"])))


def report(root, out):
    groups, counts, cfg = audit(root)
    names = cfg["profiles"]
    depth = names == exp.DEPTH_NAMES
    relation = names == exp.RELATION_NAMES
    source = exp.HISTORIES if depth or relation else root
    history_link = "../guidance/histories.json" if depth or relation else "histories.json"
    intro = (f"复用 {len(groups)} 个开发输入先前归档的 ICE 结果，最多 2 秒、128 轮。"
             if depth or relation else f"在 {len(groups)} 个开发输入上各运行一次 ICE，最多 2 秒、128 轮。冻结有序样本，")
    out.mkdir(exist_ok=True, parents=True)
    with (out / "graphs.csv").open("w", encoding="utf-8", newline="") as f:
        fields = ["key", "expected", "ice", "positive", "negative", "edges", "forward", "backward",
                  "longest_prefix", "longest_suffix"]
        writer = csv.DictWriter(f, fieldnames=fields, lineterminator="\n")
        writer.writeheader()
        for g in groups:
            writer.writerow(dict(key=g["key"], expected=g["expected"], ice=g["ice"], **g["graph"]))
    if names == exp.ACCEL_NAMES:
        return report_acceleration(root, out, groups, counts, cfg, metrics, TITLES)
    results = {}
    title = "端点关系剪枝与路径补全" if relation else "用线性进度推导路径缺口长度" if depth else "ICE 反例引导的路径补全"
    lines = [f"# {title}", "",
             f"[历史与公共判定]({history_link}) · [反例图统计](graphs.csv) · [逐项搜索与证书](results.csv) · "
             "[配对得失与查询开销](audit.json) · [配置](config.json)", "",
             intro +
             "仅对尚未判定的输入分别运行四种补全。每组均按 10 秒减去相同的 ICE 实测耗时分配预算。"
             f"收集与补全分别使用 {json.loads((source/'collection.json').read_text())['workers']} 和 "
             f"{cfg['workers']} 个进程。各方法轮换顺序，每次补全使用独立进程。", "",
             "引导最多使用剩余预算的三分之一做受限查询。每侧最多选 8 个 BFS 树叶节点，"
             "引导失败后从零步重新运行普通 BMC。达到引导查询时限但已经拿到模型时，证书检查仍受总预算约束。"
             "引导命中包括只固定了端点而没有复用转移的情况。复用列只统计真正拼接了至少一条历史边的命中。", "",
             f"离线复核 {counts['snapshots']} 份快照的 {counts['examples']} 个样本、{counts['proofs']} 份不变量、"
             f"{counts['ice_traces']} 条公共 ICE 证书和 {counts['completion_traces']} 条后续证书。"
             "对每个引导结果还核对实际前后缀与快照中的路径。", ""]
    if depth:
        lines += ["两种定深搜索沿用双向引导的端点，推导可能的缺口长度并逐个查询。Symbolic 版本保留符号变量，"
                  "完整版将已知起点且每步增量固定的坐标代入展开式。两者都保留每一步的守卫与转移。"
                  f"离线用原始 SMT 转移关系核验了 {counts['progress_checks']} 条进度等式（按方法计）。", ""]
    if relation:
        lines += ["Relation Pruning 绑定同一深度的合法端点对，排除不满足区间或同余必要条件的组合。"
                  "Relation Guidance 还在所有候选被排除时向两端回退，并代入每步都必须取到的极值增量。"
                  f"离线核验 {counts['progress_checks']} 条进度等式、{counts['projection_checks']} 项投影转移、"
                  f"{counts['exclusion_checks']} 项排除和 {counts['slope_checks']} 项强制增量。次数按方法统计。", ""]
    for suite, title in [("all", "三个开发集合计"), *TITLES.items()]:
        cases = [g for g in groups if suite == "all" or g["suite"] == suite]
        common = Counter(g["ice"] for g in cases)
        safe = sum(g["expected"] == "PROVED" for g in cases)
        results[suite] = {m: metrics(cases, m) for m in names}
        lines += [f"## {title}", "", f"公共 ICE 阶段证明 {common['PROVED']} 个，检出 {common['VIOLATED']} 个，"
                  f"{common['UNKNOWN']} 个进入补全，{common['ERROR']} 个异常。", "",
                  "| 方法 | 证明 | 检出 | 引导命中 | 复用 | 普通 BMC 命中 | 未定 | 异常 | 新增 / 丢失 | 补全秒 | 合计秒 |",
                  "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|"]
        for m, s in results[suite].items():
            via = s["via"]
            lines.append(f"| {names[m]} | {s['proved']}/{safe} | {s['violated']}/{len(cases)-safe} | "
                         f"{via.get('guided',0)} | {s['positive_reuse']} | "
                         f"{via.get('plain',0)+via.get('fallback',0)} | {s['unknown']} | {s['errors']} | "
                         f"{len(s['gains'])} / {len(s['losses'])} | {s['search_seconds']:.2f} | {s['seconds']:.2f} |")
        lines.append("")
    lines += ["## 补全阶段的查询和复用", "",
              "查询数计入所有成功和失败的补全尝试，包括引导后从零开始的回退。步数仅统计由引导直接命中且回放通过的路径。", "",
              "| 方法 | 引导查询 | 普通查询 | 总查询 | 复用步数 | 引导补全步数 |",
              "|---|---:|---:|---:|---:|---:|"]
    for m, s in results["all"].items():
        lines.append(f"| {names[m]} | {s['guided_queries']} | {s['plain_queries']} | "
                     f"{s['guided_queries']+s['plain_queries']} | {s['reused_steps']} | {s['joined_steps']} |")
    if depth:
        lines += ["", "## 深度预测的作用", "",
                  "仅统计公共 ICE 阶段未定的输入。一次命中指第一次定深查询就找到路径且通过回放。"
                  "查询次数不含离线复核，零次查询也可能已经消耗了构造展开式的时间。", "",
                  "| 方法 | 有候选深度 | 提交过定深查询 | 一次命中 | 多次后命中 | 回退命中 | 相对双向新增 / 丢失 |",
                  "|---|---:|---:|---:|---:|---:|---:|"]
        for m in DEPTH_MODES:
            active = [g[m] for g in groups if g["ice"] == "UNKNOWN"]
            s = results["all"][m]
            s["scheduled"] = sum(bool(json.loads(r["predicted_gaps"] or "[]")) for r in active)
            s["attempted"] = sum(int(r["guided_queries"] or 0) > 0 for r in active)
            s["one_shot"] = sum(r["via"] == "guided" and int(r["guided_queries"]) == 1 for r in active)
            for left, right, label in [(m, "bidirectional", "vs_bidir_gains"),
                                       ("bidirectional", m, "vs_bidir_losses")]:
                s[label] = [g["key"] for g in groups if g[left]["status"] == "VIOLATED"
                            and g[right]["status"] != "VIOLATED"]
            lines.append(f"| {names[m]} | {s['scheduled']} | {s['attempted']} | {s['one_shot']} | "
                         f"{s['via'].get('guided',0)-s['one_shot']} | {s['via'].get('fallback',0)} | "
                         f"{len(s['vs_bidir_gains'])} / {len(s['vs_bidir_losses'])} |")
    scope = "定深搜索没有加入关系剪枝。" if depth else "该实验没有自动推导搜索深度，也没有加入关系剪枝。"
    if relation:
        scope = "每项排除只适用于给定步数和端点，不会排除普通 BMC 的任何搜索深度。"
        lines += ["", "## 相对定深代入的变化", "",
                  "原始端点对只统计满足定深约束的组合。后退命中指改用较短的历史片段后由引导搜索直接检出的输入。", "",
                  "| 方法 | 原始端点对 | 排除对数 | 涉及输入 | 候选深度数减少的输入 | 后退命中 | 新增 / 丢失 |",
                  "|---|---:|---:|---:|---:|---:|---:|"]
        for m in RELATION_MODES:
            s = results["all"][m]
            relation_metrics(groups, m, s)
            lines.append(f"| {names[m]} | {s['candidate_pairs']} | {s['rejected_pairs']} | {s['affected']} | "
                         f"{s['fewer_depths']} | {len(s['rescued'])} | "
                         f"{len(s['vs_depth_gains'])} / {len(s['vs_depth_losses'])} |")
    lines += ["", "## 读表说明", "",
              "新增与丢失逐输入对比采用同一 ICE 历史的普通 BMC 补全。普通 BMC 命中含对照组直接搜索或引导后的回退。"
              "计时累计所有正常返回的测量，包含未定、在线回放和失败查询。合计时间给每种方法计入一次对应的 ICE 成本，"
              "不计进程启动、输入与快照反序列化以及离线审计。进程异常单列，不填补缺失耗时。", "",
              f"每个方法只测一轮。引导搜索返回的路径不保证全局最短。{scope}"
              "求解器只接收开发输入和对应的快照，参考答案仅用于离线核验与统计。", ""]
    dump(out / "audit.json", dict(csv_sha256=cfg["csv_sha256"], checked=dict(counts), results=results))
    (out / "RESULTS.md").write_text("\n".join(lines), encoding="utf-8")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--results", type=Path, default=ice.ROOT)
    parser.add_argument("--output-dir", type=Path)
    args = parser.parse_args()
    report(args.results, args.output_dir or args.results)
