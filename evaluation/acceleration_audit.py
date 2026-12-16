"""Check compressed paths, including ICE provenance, and report acceleration costs."""

import json
import math
import sys

from loopinv import m41
from loopinv.acceleration import MAX_PHASES, MAX_ENDPOINTS
from loopinv.depth import progress_forms
from loopinv.relations import plan
from loopinv.suites import dump
from loopinv.trace import SEGMENT_SCHEMA, check_trace


def _walk(point, segment):
    if segment["repeat"] != 1 or "drift" in segment:
        raise ValueError("expected an explicit ICE fragment")
    path = [point]
    for _, delta in segment["steps"]:
        path.append(tuple(x+y for x, y in zip(path[-1], delta)))
    return path


def _end(point, segment):
    n = segment["repeat"]
    change = [sum(d) for d in zip(*(delta for _, delta in segment["steps"]))]
    return tuple(x+n*d+n*(n-1)//2*q for x, d, q in
                 zip(point, change, segment.get("drift", [0]*len(point))))


def validate_acceleration(loop, graph, method, row):
    meta = json.loads(row["acceleration"])
    if (not 0 <= meta["checks"] <= meta["queries"] or not math.isfinite(meta["elapsed_ms"])
            or not 0 <= meta["elapsed_ms"] <= float(row["search_ms"])+.002):
        raise ValueError("invalid acceleration accounting")
    if row["via"] != "accelerated":
        if meta["stop"] == "verified":
            raise ValueError("misattributed accelerator hit")
        return meta
    if (row["status"] != "VIOLATED" or meta["stop"] != "verified"
            or int(row["guided_queries"]) or int(row["plain_queries"])):
        raise ValueError("inconsistent acceleration record")
    trace = json.loads(row["trace"])
    check_trace(loop, trace)
    if trace["schema"] != SEGMENT_SCHEMA or trace["source"] != method:
        raise ValueError("unexpected accelerated certificate")
    a, k, b = [int(row[key]) for key in ("prefix", "gap", "suffix")]
    if (min(a, k, b) < 0 or trace["depth"] != int(row["depth"]) or trace["depth"] != a+k+b
            or a != meta["prefix"] or b != meta["suffix"]):
        raise ValueError("wrong acceleration lengths")
    segments = trace["segments"]
    middle = segments[int(a > 0):len(segments)-int(b > 0)]
    single = method == "accelerate-single"
    if (len(middle) != meta["phases"] or len(middle) > (1 if single else MAX_PHASES)
            or any(len(v["steps"]) > (1 if single else 3) for v in middle)
            or sum(v["repeat"]*len(v["steps"]) for v in middle) != k
            or meta["checks"] < len(segments)):
        raise ValueError("inconsistent accelerated phase count")
    if not meta["anchored"]:
        if a or b:
            raise ValueError("unanchored search claimed ICE edges")
        return meta
    initial = tuple(trace["initial"])
    left = _walk(initial, segments[0]) if a else [initial]
    s = t = left[-1]
    for part in middle:
        t = _end(t, part)
    right = _walk(t, segments[-1]) if b else [t]
    bound = sys.maxsize - 1
    starts, ends = graph.endpoints(loop, "relation", MAX_ENDPOINTS, bound)
    pairs = plan(loop, graph, progress_forms(loop), starts, ends, bound, MAX_ENDPOINTS, retreat=True)["pairs"]
    if (not any((p["start"], p["end"], p["gap"]) == (s, t, k) for p in pairs)
            or len(left) != a+1 or len(right) != b+1 or left != graph.prefix(s) or right != graph.suffix(t)):
        raise ValueError("ICE fragment not present in the snapshot")
    return meta


def report_acceleration(root, out, groups, counts, cfg, metrics, titles):
    results = {}
    profiles = cfg["profiles"]
    lines = ["# 循环加速与压缩证书", "",
             "[逐输入测量与证书](results.csv) · [配对得失](audit.json) · [配置](config.json) · "
             "[ICE 历史](../guidance/histories.json) · [反例图](graphs.csv)", "",
             f"沿用 {len(groups)} 个开发输入的归档快照及共享判定。每例总预算 10 秒，扣除原 ICE 实测时间后，"
             f"四种补全得到相同的剩余预算。每次补全独立运行，轮换方法顺序，最多 {cfg['workers']} 个进程。"
             "同一历史的四组结果按输入配对。两种加速模式先用至多 1 秒且不超过剩余预算的四分之一尝试压缩路径，"
             "失败后按同一截止时间继续运行关系引导和普通 BMC。", "",
             "单段模式允许一个重复分支，多段模式允许最多 6 个阶段，还能尝试长度为 2 或 3 的周期。"
             "两种方法都先尝试 ICE 端点，随后允许任意合法入口和错误出口。阶段数不含两端复用的 ICE 片段。", "",
             f"复核了 {counts['snapshots']} 份快照、{counts['examples']} 个样本、{counts['proofs']} 个不变量、"
             f"{counts['ice_traces']} 条共享错误路径及 {counts['completion_traces']} 条补全证书。"
             f"其中 {counts['segmented']} 条为压缩证书，逐段用原程序检查有无违反中间转移的整数下标。", ""]
    for suite, title in [("all", "三个开发集合计"), *titles.items()]:
        cases = [g for g in groups if suite == "all" or g["suite"] == suite]
        safe = sum(g["expected"] == "PROVED" for g in cases)
        common = sum(g["ice"] == "VIOLATED" for g in cases)
        stats = results[suite] = {}
        lines += [f"## {title}", "", f"共享 ICE 已检出 {common} 个错误。新增与丢失逐例对比本轮关系引导。", "",
                  "| 方法 | 证明 | 检出 | 加速命中 | 关系引导命中 | 普通 BMC 命中 | 未定 | 异常 | 新增 / 丢失 | 补全秒 | 合计秒 |",
                  "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|"]
        for m, name in profiles.items():
            s = stats[m] = metrics(cases, m)
            via = s["via"]
            for left, right, label in [(m, "relation", "vs_relation_gains"), ("relation", m, "vs_relation_losses")]:
                s[label] = [g["key"] for g in cases if g[left]["status"] == "VIOLATED"
                            and g[right]["status"] != "VIOLATED"]
            meta = [json.loads(g[m]["acceleration"]) for g in cases if g[m].get("acceleration")]
            s["accelerator_queries"] = sum(r["queries"] for r in meta)
            s["certification_queries"] = sum(r["checks"] for r in meta)
            s["refinements"] = sum(r["refinements"] for r in meta)
            s["anchors_used"] = sum(r["anchored"] for r in meta)
            s["accelerator_seconds"] = round(sum(r["elapsed_ms"] for r in meta)/1000, 3)
            s["total_queries"] = s["guided_queries"]+s["plain_queries"]+s["accelerator_queries"]
            lines.append(f"| {name} | {s['proved']}/{safe} | {s['violated']}/{len(cases)-safe} | "
                         f"{via.get('accelerated',0)} | {via.get('guided',0)} | "
                         f"{via.get('plain',0)+via.get('fallback',0)} | {s['unknown']} | {s['errors']} | "
                         f"{len(s['vs_relation_gains'])} / {len(s['vs_relation_losses'])} | "
                         f"{s['search_seconds']:.2f} | {s['seconds']:.2f} |")
        lines.append("")
    lines += ["## 补全查询开销", "",
              "| 方法 | 加速搜索 | 分段检查 | 关系引导 | 普通 BMC | 总查询 | 使用 ICE 端点的加速命中 | 反例细化 |",
              "|---|---:|---:|---:|---:|---:|---:|---:|"]
    for m, s in results["all"].items():
        checks = s["certification_queries"]
        lines.append(f"| {profiles[m]} | {s['accelerator_queries']-checks} | {checks} | {s['guided_queries']} | "
                     f"{s['plain_queries']} | {s['total_queries']} | {s['anchors_used']} | {s['refinements']} |")
    lines += ["", "## 十万步错误样例", "",
              "耗时为本轮多段模式测量，字节数按 CSV 内的紧凑 JSON 证书计算。", "",
              "| 输入 | 判定 | 前缀 | 连接步数 | 后缀 | 合成阶段 | 证书字节 | 补全毫秒 | 含 ICE 毫秒 |",
              "|---|---|---:|---:|---:|---:|---:|---:|---:|"]
    for g in groups:
        if g["suite"] == "deep" and g["key"].endswith("_100000_b"):
            r = g["accelerate"]
            n = json.loads(r["acceleration"])["phases"] if r.get("acceleration") else ""
            lines.append(f"| {g['key']} | {r['status']} | {r['prefix']} | {r['gap']} | {r['suffix']} | "
                         f"{n} | {len(r['trace'].encode())} | {r['search_ms']} | {r['elapsed_ms']} |")
    lines += ["", "每例只测一轮。合计耗时包括各输入的 ICE、成功或失败的搜索、在线证书检查和未定结果，"
              "排除进程启动、反序列化、离线审计与缺失的异常耗时。查询数包括失败和回退，排除公共 ICE 阶段。"
              "加速搜索不保证最短路径，未找到路径不代表程序安全。", ""]
    dump(out / "audit.json", dict(csv_sha256=m41.digest(root / "results.csv"), checked=dict(counts), results=results))
    (out / "RESULTS.md").write_text("\n".join(lines), encoding="utf-8")
