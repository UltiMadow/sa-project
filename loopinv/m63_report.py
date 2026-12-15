"""Audit conditional equality candidates, certificates, matched runs and repeatability."""

from __future__ import annotations

import argparse
import json
import math
from pathlib import Path
from statistics import median

from . import m5, m5_report, m6_report, m41, m63, phase_equalities, synthetic_modular
from .affine_proof import explain
from .challenge import witness
from .ice import Budget
from .linear import branch_arms
from .m41_report import audit_profiles, total
from .m42bc_report import count
from .model import ExpressionParser
from .suites import dump, suite_label
from .synthesis import syntax_atoms
from .templates import Evidence


def short_error(loop):
    """Look for an actual error offline, leaving the measured UNKNOWN unchanged."""
    for depth in range(3):
        try:
            trace = witness(loop, depth, error=True)
        except ValueError:
            continue
        points = [tuple(state[name] for name in loop.names) for state in trace]
        events = [("initialization", points[0], None)]
        events.extend(("preservation", p, q) for p, q in zip(points, points[1:]))
        events.append(("exit", points[-1], None))
        m6_report.check_evidence(loop, events)
        return trace
    return None


def validate(loop, row, counts):
    enabled = row["profile"] == "M6.3"
    base = dict(row, profile="M6") if enabled else row
    m6_report.validate(loop, base, counts)
    if enabled and row["split"] in m41.MANIFESTS and row["status"] == "UNKNOWN":
        trace = short_error(loop)
        if trace is not None:
            counts["short_errors"] += 1
            row["error_trace"] = trace
    s = json.loads(row["phase_equalities"])
    if not enabled or not json.loads(row["routing"]) or row["split"] == "replay":
        if s:
            raise ValueError("unexpected phase equality experiment")
        return
    start, clauses, sizes, prefix = (s[k] for k in ("start", "clauses", "sizes", "prefix"))
    limit = 4 if row["split"] == "full" else m41.CLAUSES
    if (not 0 <= start <= int(row["rounds"]) - len(sizes)
            or not 0 <= s["elapsed_ms"] <= float(row["elapsed_ms"]) + 0.001
            or len(clauses) > limit or len(sizes) > phase_equalities.MAX_ROUNDS
            or any(n < 1 for n in sizes) or any(a <= b for a, b in zip(sizes, sizes[1:]))
            or s["stop"] not in ("", "no-clauses", "no-separator", "no-clauses-left", "round-cap")
            or (s["stop"] == "round-cap" and len(sizes) != phase_equalities.MAX_ROUNDS)
            or (not start and (prefix or clauses or sizes or s["stop"]))
            or (start and len(prefix) != json.loads(row["modular"])["prefix"])
            or (not clauses and (sizes or s["evidence"] or (start and s["stop"] != "no-clauses")))
            or (clauses and (s["stop"] == "no-clauses" or len(s["evidence"]) != start + max(0, len(sizes)-1)))):
        raise ValueError("invalid phase equality statistics")
    if prefix:
        events = [("initialization", prefix[0], None)]
        events.extend(("preservation", p, q) for p, q in zip(prefix, prefix[1:]))
        m6_report.check_evidence(loop, events)
        counts["prefix_states"] += len(prefix)
    if not clauses:
        return
    history = m6_report.check_evidence(loop, s["evidence"])
    counts["regional_samples"] += len(history)
    points = Evidence.collect(history[:start]).positive
    points.update(map(tuple, prefix))
    budget = Budget(10000)
    post = syntax_atoms(ExpressionParser(loop.names), [loop.syntax.exit], budget)
    expected, _ = phase_equalities.hypotheses(branch_arms(loop), post, points, limit, budget,
                                               [g.coefficients for g in loop.guard_bounds])
    if clauses != [c.display(loop.names) for c in expected]:
        raise ValueError("conditional equalities do not match the recorded positives")
    counts["regional_clauses"] += len(clauses)
    if sizes and not s["stop"] and row["status"] == "PROVED":
        parts = row["invariant"].split(" and ")
        used = {c for c in parts if " or " in c}
        if not used or not used <= set(clauses) or len(parts) != sizes[-1] or int(row["linear_queries"]):
            raise ValueError("invalid phase equality proof")
        removed = m5_report.check_without_modular(loop, row["invariant"], used)
        without_modular = (m5_report.check_without_modular(loop, row["invariant"])
                           if "%" in row["invariant"] else None)
        row["regional"] = dict(without_clauses=removed, without_modular=without_modular,
                               **explain(loop, row["invariant"], s["evidence"]))
        counts["regional_proofs"] += 1
        counts["without_clauses_" + removed] += 1
        counts["regional_explanation_checks"] += row["regional"]["checks"]


def audit(root, suite):
    expected = m63.experiment(suite)
    config = json.loads((root / suite / "config.json").read_text(encoding="utf-8"))
    if ((suite == "serial" and config["workers"] != 1) or (suite == "parallel" and config["workers"] < 2)):
        raise ValueError("invalid stability configuration")
    extra = {}
    if suite == "modular":
        extra["reference_audit"] = synthetic_modular.validate(json.loads(m5.MANIFEST.read_text(encoding="utf-8")))
    data, report = audit_profiles(root / suite, config, expected, validate, inputs=m63.inputs(suite), **extra)
    report["certificates"] = [dict(split=split, case=name, coefficient=k, **g["M6.3"]["regional"])
                              for (split, name, k), g in data.items() if "regional" in g["M6.3"]]
    if suite == "dev":
        report["errors"] = [dict(split=split, case=name, coefficient=k, expected=g["M6.3"]["expected"],
                                 trace=g["M6.3"]["error_trace"])
                            for (split, name, k), g in data.items() if "error_trace" in g["M6.3"]]
    return data, report


def stability(data, profiles):
    lines = ["", "## 重复性", "",
             "每个输入与方法独立运行五次。时间统计含未定结果。不同判定数超过 1 表示同一输入发生波动。",
             "", "| 样例 | 改写 | 方法 | 获证 | 不同判定数 | 不同证明文本数 | 最小 ms | 中位 ms | 最大 ms | 查询范围 |",
             "| --- | --- | --- |" + " ---: |"*7]
    for name, k in dict.fromkeys(key[1:] for key in data):
        for p in profiles:
            rows = [g[p] for key, g in data.items() if key[1:] == (name, k)]
            times = [float(r["elapsed_ms"]) for r in rows]
            queries = [int(r["queries"]) for r in rows]
            n = sum(r["status"] == "PROVED" for r in rows)
            proofs = {r["invariant"] for r in rows if r["status"] == "PROVED"}
            lines.append(f"| {name} | {k or '原版'} | {p} | {n}/{len(rows)} | {len({r['status'] for r in rows})} | "
                         f"{len(proofs)} | {min(times):.1f} | {median(times):.1f} | {max(times):.1f} | "
                         f"{min(queries)}–{max(queries)} |")
    return lines


def summary(data, workers, suite):
    profiles = tuple(next(iter(data.values())))
    full = {k: g for k, g in data.items() if k[0] != "replay"}
    eligible = {k for k, g in full.items() if suite != "modular" or g["M6"]["expected"] == "valid"}
    solved = {p: {k for k, g in full.items() if g[p]["status"] == "PROVED"} for p in profiles}
    base = solved["M6"]
    title = {"dev": "开发集", "modular": "Synthetic-Modular", "scale": "Scalability",
             "parallel": "并行稳定性", "serial": "串行稳定性"}[suite]
    lines = [f"# M6.3 {title}", "",
             f"每次独立启动进程，最多 {workers} 个进程同时运行。每次限 10 秒、128 轮。"
             "累计时间包含未定结果，排除启动、换元核验及离线审计。新增和丢失相对本轮 M6。",
             ""]
    if suite == "modular":
        lines += ["按 24 个安全输入计算证明率。6 个错误输入只计入开销和误证统计。", ""]
    if suite == "scale":
        lines += ["完整合成统计 60 个输入。另列 30 组固定样本的选解一致性。", ""]
    lines += ["| 方法 | 获证 | 证明率 | 新增 | 丢失 | 误证 | 累计秒 | 中位 ms | 查询 | 轮数 | 线性拟合秒 |",
              "| --- |" + " ---: |"*10]
    for p, ok in solved.items():
        rows = [g[p] for g in full.values()]
        bad = sum(r["expected"] == "invalid" and r["status"] == "PROVED" for r in rows)
        lines.append(f"| {p} | {len(ok)}/{len(eligible)} | {len(ok)/len(eligible):.2%} | {len(ok-base)} | "
                     f"{len(base-ok)} | {bad} | {total(rows):.3f} | {median(float(r['elapsed_ms']) for r in rows):.1f} | "
                     f"{count(rows,'queries'):,} | {count(rows,'rounds'):,} | {total(rows, 'linear_ms'):.3f} |")
    if suite == "dev":
        errors = sum("error_trace" in g["M6.3"] for g in full.values())
        lines += ["", f"M6.3 的 {len(full)-len(solved['M6.3'])} 个未定输入中，"
                  f"离线展开 0 至 2 步找到并重放了 {errors} 个输入的错误路径。原始判定与标签保持不变。"]
        lines += ["", "| 方法 | P95 ms | P99 ms | 最慢 ms | 生成查询 | 选解查询 | 验证查询 |",
                  "| --- |" + " ---: |"*6]
        for p in profiles:
            rows = [g[p] for g in full.values()]
            times = sorted(float(r["elapsed_ms"]) for r in rows)
            p95, p99 = (times[math.ceil(q * len(times)) - 1] for q in (0.95, 0.99))
            lines.append(f"| {p} | {p95:.1f} | {p99:.1f} | {times[-1]:.1f} | "
                         f"{count(rows,'generation_queries'):,} | {count(rows,'selection_queries'):,} | "
                         f"{count(rows,'verification_queries'):,} |")
        lines += ["", "| 方法 | 原版获证 | 改写获证 | 原版获证后的改写保留 | 保留率 |",
                  "| --- | ---: | ---: | ---: | ---: |"]
        originals = {k for k in full if not k[2]}
        for p, ok in solved.items():
            available = {k for k in full if k[2] and (*k[:2], "") in ok}
            n = len(available & ok)
            lines.append(f"| {p} | {len(originals & ok)}/{len(originals)} | {len(ok-originals)}/{len(full)-len(originals)} | "
                         f"{n}/{len(available)} | {n/len(available):.2%} |")
    lines += ["", "| 分组 | 方法 | 获证或重放一致 | 累计秒 | 查询 | 轮数 |", "| --- | --- | ---: | ---: | ---: | ---: |"]
    groups = [(s if suite in m63.STABILITY else suite_label(s), [k for k in data if k[0] == s])
              for s in dict.fromkeys(k[0] for k in data)]
    if suite == "dev" or suite in m63.STABILITY:
        groups += [("三个漏证改写", [k for k in data if k[1:] in m63.MISSED]),
                   ("三个时间敏感输入", [k for k in data if k[1:] in m63.SENSITIVE])]
    if suite == "dev":
        groups += [("M6 原目标", [k for k in data if k[1] == "lam4inv_187" or (k[1] == "lam4inv_186" and k[2])])]
        families = {name for name, _ in m63.MISSED + m63.SENSITIVE}
        groups += [("四个重点程序的全部版本", [k for k in data if k[1] in families]),
                   ("其余开发输入", [k for k in data if k[1] not in families])]
    for name, keys in groups:
        for p in profiles:
            rows = [data[k][p] for k in keys]
            n = sum(r["status"] in ("CONSISTENT", "PROVED") for r in rows)
            lines.append(f"| {name} | {p} | {n}/{len(rows)} | {total(rows):.3f} | "
                         f"{count(rows, 'queries'):,} | {count(rows, 'rounds'):,} |")
    rows = [g["M6.3"] for g in full.values()]
    stats = [json.loads(r["phase_equalities"]) for r in rows]
    lines += ["", f"共 {sum(bool(s.get('clauses')) for s in stats)} 次生成条件等式，"
              f"{sum(bool(s.get('sizes')) for s in stats)} 次提交验证，"
              f"{sum('regional' in r for r in rows)} 次直接获证。"
              f"构造与筛选累计 {sum(s.get('elapsed_ms',0) for s in stats)/1000:.3f} 秒，已计入总时间。"]
    if suite in m63.STABILITY:
        lines.extend(stability(data, profiles))
    else:
        changes = sorted((solved["M6.3"] ^ base) | {k for k in full if k[1:] in m63.MISSED + m63.SENSITIVE})
        if changes:
            lines += ["", "## 目标与相对 M6 的判定差异", "",
                      "| 样例 | 改写 | 方法 | 结果 | 毫秒 | 查询 | 轮数 |", "| --- | --- | --- | --- | ---: | ---: | ---: |"]
            for key in changes:
                for p in profiles:
                    r = full[key][p]
                    lines.append(f"| {key[1]} | {key[2] or '原版'} | {p} | {r['stop'] or r['status']} | "
                                 f"{r['elapsed_ms']} | {r['queries']} | {r['rounds']} |")
    return "\n".join(lines) + "\n"


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--results", type=Path, default=m63.OUTPUT)
    parser.add_argument("--output-dir", type=Path, default=m63.OUTPUT)
    parser.add_argument("--suite", choices=m63.SUITES, default="dev")
    args = parser.parse_args()
    data, report = audit(args.results, args.suite)
    out = args.output_dir / args.suite
    dump(out / "audit.json", report)
    (out / "comparison.md").write_text(summary(data, report["workers"], args.suite), encoding="utf-8")
    print({k: v for k, v in report.items() if k not in ("certificates", "errors", "reference_audit")})
