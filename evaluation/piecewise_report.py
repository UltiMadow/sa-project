"""Audit paired phase synthesis and replay every archived proof and witness."""

import argparse
import json
import math
from pathlib import Path

from loopinv import piecewise
from loopinv.suites import dump
from . import reachability
from . import scheduling_report as base

CONTROL = "schedule-fixed"
METHOD = "piecewise"


def check_attempt(row, *, key=METHOD, max_rounds=piecewise.MAX_ROUNDS):
    """Check the recorded subset against the proof independently parsed by base.audit."""
    if row["status"] == "ERROR":
        if row[key]:
            raise ValueError("aborted search cannot supply phase statistics")
        return None
    data = json.loads(row[key])
    clauses, sizes, chosen = data["clauses"], data["sizes"], data["selected"]
    if (not 0 <= data["generation_queries"] <= int(row["ice_queries"])
            or not 0 <= data["elapsed_ms"] <= float(row["ice_ms"])+0.02
            or len(sizes) > min(int(row["rounds"]), max_rounds)
            or any(not 0 < s <= len(clauses) for s in sizes)
            or any(a <= b for a, b in zip(sizes, sizes[1:]))
            or any(not 0 <= i < len(clauses) for i in chosen)
            or chosen != sorted(set(chosen)) or len(chosen) != (sizes[-1] if sizes else 0)
            or key == METHOD and any(not 0 < len(p["cuts"]) < piecewise.MAX_PHASES for p in data["partitions"])
            or bool(clauses) != bool(data["partitions"])
            or data["proved"] != (data["stop"] == "verified")):
        raise ValueError(f"inconsistent {key} statistics")
    if data["proved"] and (row["status"] != "PROVED" or not chosen
                           or row["invariant"] != " and ".join(clauses[i] for i in chosen)):
        raise ValueError("phase selection does not match the verified invariant")
    return data


def report(root, output):
    config, pairs = base.audit(root, compare_piecewise=True)
    cases = {c["name"]: c["family"] for c in reachability.load("aeval")} if config["suite"] == "dev" else {}
    attempts, proofs, errors = [], [], []
    for p in pairs:
        if p[CONTROL]["piecewise"]:
            raise ValueError("control contains piecewise feedback")
        for m in config["profiles"]:
            if p[m]["status"] == "ERROR":
                errors.append(dict(case=p["case"], method=m, reason=p[m]["reason"]))
        r = p[METHOD]
        attempt = check_attempt(r)
        if attempt is not None:
            attempts.append(attempt)
            if attempt["proved"]:
                proofs.append(p["case"])
    groups = {s: {m: base.metrics([p for p in pairs if p["suite"] == s], m) for m in config["profiles"]}
              for s in dict.fromkeys(p["suite"] for p in pairs)}
    stats = {m: base.metrics(pairs, m) for m in config["profiles"]}
    safe = sum(p["expected"] == "PROVED" for p in pairs)
    changes = base.differences(pairs, CONTROL, METHOD)
    generated = sum(bool(a["clauses"]) for a in attempts)
    tried = sum(bool(a["sizes"]) for a in attempts)
    refined = sum(len(a["sizes"]) > 1 for a in attempts)
    queries = sum(a["generation_queries"] for a in attempts)
    seconds = math.fsum(a["elapsed_ms"] for a in attempts)/1000
    dump(output/"audit.json", dict(safe=safe, unsafe=len(pairs)-safe, stats=stats, groups=groups,
         differences=changes, errors=errors, generated=generated, tried=tried, refined=refined,
         piecewise_proofs=proofs, generation_queries=queries, generation_selection_s=round(seconds, 6)))
    label = "开发集" if config["suite"] == "dev" else "回归集"
    lines = [f"# 分段仿射不变量 · {label}", "",
             "[逐例结果与证据](results.csv) · [配置和输入摘要](config.json) · [核验统计](audit.json)", "",
             f"共 {len(pairs)} 个输入，单例 10 秒，证明最多 2 秒、128 轮。两组均采用固定预算交替调度。"
             f"每次独立运行，轮换派发顺序，最多 {config['workers']} 个并发进程。"
             "所有肯定判定均已独立检查。累计时间包括失败、超时清理和在线核验。"
             "异常计入分母和累计时间，异常进程缺失的查询数不计入合计。", "",
             "| 方法 | 安全证明 | 错误检出 | 判定率 | 未定 | 异常 | 查询数 | 累计秒 | 中位毫秒 | P95 毫秒 |",
             "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|"]
    for m, x in stats.items():
        lines.append(f"| {m} | {x['proved']}/{safe} | {x['violated']}/{len(pairs)-safe} | "
                     f"{(x['proved']+x['violated'])/len(pairs):.2%} | {x['unknown']} | {x['errors']} | "
                     f"{x['queries']} | {x['seconds']:.2f} | {x['median_ms']:.2f} | {x['p95_ms']:.2f} |")
    lines += ["", "## 分组结果", "",
              "判定列依次为安全证明数和错误检出数。耗时按所有输入累计。", "",
              "| 数据集 | 原调度 | 加入分段候选 | 原调度秒 | 加入分段候选秒 |", "|---|---:|---:|---:|---:|"]
    for s, group in groups.items():
        a, b = group[CONTROL], group[METHOD]
        lines.append(f"| {base.TITLES[s]} | {a['proved']} / {a['violated']} | {b['proved']} / {b['violated']} "
                     f"| {a['seconds']:.2f} | {b['seconds']:.2f} |")
    lines += ["", "## 候选生成和配对差异", "",
              f"{generated} 个输入生成了分段候选，{tried} 个实际提交验证，{refined} 个经过反馈后再次尝试，"
              f"{len(proofs)} 个由分段候选直接证明。生成阶段共 {queries} 次 SMT 查询，"
              f"生成及筛选累计 {seconds:.3f} 秒。", ""]
    for status in ("PROVED", "VIOLATED"):
        for k, verb in (("gained", "新增"), ("lost", "丢失")):
            names = changes[status][k]
            lines.append(f"- {status} {verb} {len(names)} 个" + ("，" + "、".join(names) if names else "") + "。")
    if cases:
        lines += ["", "## AE-VAL 的窗口与嵌套阈值程序", "",
                  "| 安全输入 | 程序族 | 原调度 | 加入分段候选 | 分段直接证明 | 轮数 | 查询数 | 毫秒 |",
                  "|---|---|---|---|---|---:|---:|---:|"]
        for p in pairs:
            if p["suite"] != "aeval" or p["expected"] != "PROVED":
                continue
            family = cases[p[METHOD]["case"]]
            if family in ("window", "threshold"):
                r = p[METHOD]
                direct = "是" if p["case"] in proofs else "否"
                lines.append(f"| {r['case']} | {family} | {p[CONTROL]['status']} | {r['status']} | {direct} "
                             f"| {r['rounds']} | {r['queries']} | {r['elapsed_ms']} |")
    for e in errors:
        lines += ["", f"{e['case']} 的 {e['method']} 运行异常，{e['reason']}。"]
    (output/"RESULTS.md").write_text("\n".join(lines)+"\n", encoding="utf-8")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--results", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path)
    args = parser.parse_args()
    report(args.results, args.output_dir or args.results)
