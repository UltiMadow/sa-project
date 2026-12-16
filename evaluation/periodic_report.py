"""Recheck periodic proofs and witnesses and rebuild the paired comparison."""

import argparse
import json
from collections import Counter
from pathlib import Path

from loopinv import periodic
from loopinv.suites import dump
from . import piecewise_report, reachability
from . import scheduling_report as base

CONTROL = "piecewise"
METHOD = "periodic"


def check_attempt(row):
    prior = piecewise_report.check_attempt(row)
    data = piecewise_report.check_attempt(row, key=METHOD, max_rounds=periodic.MAX_ROUNDS)
    if data is None:
        return None
    trace = json.loads(row["trace"]) if row.get("trace") else None
    if (data["stop"] == "periodic-prefix") != bool(trace and trace["source"] == "periodic-prefix"):
        raise ValueError("inconsistent periodic witness")
    if data["stop"] == "periodic-prefix" and (trace["depth"] >= periodic.MAX_PREFIX or data["sizes"]):
        raise ValueError("invalid prefix depth or selection")
    partitions = data["partitions"]
    if (data["generation_queries"] + prior["generation_queries"] > int(row["ice_queries"])
            or prior["proved"] and data["proved"]
            or len(partitions) > 2 or len({p["kind"] for p in partitions}) > 1):
        raise ValueError("inconsistent candidate sources")
    for p in partitions:
        if p["kind"] == "prefix-tail":
            if (len(partitions) != 1 or len(data["clauses"]) != 1
                    or min(p["frontier"], p["prefix"]) < 1
                    or p["frontier"] + p["prefix"] > periodic.MAX_PREFIX):
                raise ValueError("invalid prefix")
        elif p["kind"] == "translation":
            if (p["edges"] < 0 or not all(0 <= i < periodic.MAX_MODULUS for i in p["roots"])
                    or p["roots"] != sorted(set(p["roots"]))):
                raise ValueError("invalid residue graph")
        else:
            raise ValueError("unknown analysis")
    return data


def report(root, output):
    config, pairs = base.audit(root, compare_periodic=True)
    cases = ({c["name"] for c in reachability.load("aeval") if c["family"] == "periodic-guard"}
             if config["suite"] == "dev" else set())
    attempts, proofs, witnesses, errors = [], {}, {}, []
    for p in pairs:
        if p[CONTROL]["periodic"]:
            raise ValueError("unexpected periodic feedback in control")
        piecewise_report.check_attempt(p[CONTROL])
        for m in config["profiles"]:
            if p[m]["status"] == "ERROR":
                errors.append(dict(case=p["case"], method=m, reason=p[m]["reason"]))
        data = check_attempt(p[METHOD])
        if data is not None:
            attempts.append(data)
            if data["proved"]:
                proofs[p["case"]] = data["partitions"][0]["kind"]
            if data["stop"] == "periodic-prefix":
                witnesses[p["case"]] = int(p[METHOD]["depth"])

    def metrics(subset):
        return {m: base.metrics(subset, m) for m in config["profiles"]}

    groups = {s: metrics([p for p in pairs if p["suite"] == s]) for s in dict.fromkeys(p["suite"] for p in pairs)}
    stats = metrics(pairs)
    safe = sum(p["expected"] == "PROVED" for p in pairs)
    unsafe = len(pairs)-safe
    changes = base.differences(pairs, CONTROL, METHOD)
    generated = sum(bool(a["clauses"]) for a in attempts)
    tried = sum(bool(a["sizes"]) for a in attempts)
    refined = sum(len(a["sizes"]) > 1 for a in attempts)
    queries = sum(a["generation_queries"] for a in attempts)
    seconds = round(sum(a["elapsed_ms"] for a in attempts)/1000, 6)
    gained = Counter(proofs.get(case, "other") for case in changes["PROVED"]["gained"])
    target = [p for p in pairs if p["suite"] == "aeval" and p[CONTROL]["case"] in cases]
    other = [p for p in pairs if p not in target]
    output.mkdir(parents=True, exist_ok=True)
    dump(output/"audit.json", dict(safe=safe, unsafe=unsafe, stats=stats, groups=groups,
         differences=changes, errors=errors, generated=generated, tried=tried, refined=refined,
         periodic_proofs=proofs, prefix_witnesses=witnesses, gained_by_source=dict(gained), generation_queries=queries,
         generation_selection_s=seconds, periodic_family=metrics(target) if target else {},
         outside_family=metrics(other)))
    label = "开发集" if config["suite"] == "dev" else "回归集"
    lines = [f"# 周期仿射不变量 · {label}", "",
             "[逐例结果与证据](results.csv) · [配置与输入摘要](config.json) · [复核统计](audit.json)", "",
             f"共 {len(pairs)} 个输入。两组均采用固定预算交替调度，每例 10 秒，证明最多 2 秒、128 轮。"
             f"每次从头求解，轮换派发顺序，最多 {config['workers']} 个并发进程。"
             "累计时间为逐例求和，包含失败、超时清理和在线核验。异常计入分母和时间，缺失查询不计入合计。"
             "表中所有证明和错误路径均已独立复核。", "",
             "| 方法 | 安全证明 | 错误检出 | 判定率 | 未定 | 异常 | 查询数 | 累计秒 | 中位毫秒 | P95 毫秒 |",
             "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|"]
    for m, x in stats.items():
        lines.append(f"| {m} | {x['proved']}/{safe} | {x['violated']}/{unsafe} | "
                     f"{(x['proved']+x['violated'])/len(pairs):.2%} | {x['unknown']} | {x['errors']} | "
                     f"{x['queries']} | {x['seconds']:.2f} | {x['median_ms']:.2f} | {x['p95_ms']:.2f} |")
    lines += ["", "## 分组结果", "", "判定列依次为安全证明数和错误检出数。", "",
              "| 数据集 | piecewise | periodic | piecewise 秒 | periodic 秒 |", "|---|---:|---:|---:|---:|"]
    for s, group in groups.items():
        a, b = group[CONTROL], group[METHOD]
        lines.append(f"| {base.TITLES[s]} | {a['proved']} / {a['violated']} | {b['proved']} / {b['violated']} "
                     f"| {a['seconds']:.2f} | {b['seconds']:.2f} |")
    lines += ["", "## 周期候选和配对差异", "",
              f"{generated} 个输入生成了周期候选，{tried} 个提交验证，{refined} 个经反馈后重试，"
              f"{len(proofs)} 个由周期候选直接证明。生成共 {queries} 次 SMT 查询，"
              f"生成及筛选累计 {seconds:.3f} 秒。", "",
              f"新增证明中，周期平移贡献 {gained['translation']} 个，有限前缀与归纳尾段贡献 "
              f"{gained['prefix-tail']} 个，其他路径贡献 {gained['other']} 个。"
              f"枚举前缀时直接发现并完成回放的错误路径有 {len(witnesses)} 条。", ""]
    for status in ("PROVED", "VIOLATED"):
        for key, verb in (("gained", "新增"), ("lost", "丢失")):
            names = changes[status][key]
            lines.append(f"- {status} {verb} {len(names)} 个" + ("，" + "、".join(names) if names else "") + "。")
    if target:
        lines += ["", "## AE-VAL 周期守卫程序", "",
                  "时间单位为毫秒。最后两列均为 periodic 的数据。", "",
                  "| 输入 | piecewise | periodic | 原耗时 | 新耗时 | 查询 | 周期模块的贡献 |",
                  "|---|---|---|---:|---:|---:|---|"]
        for p in target:
            a, b = p[CONTROL], p[METHOD]
            kind = proofs.get(p["case"], "—")
            if p["case"] in witnesses:
                kind = f"前缀回放 {witnesses[p['case']]} 步"
            lines.append(f"| {b['case']} | {a['status']} | {b['status']} | {a['elapsed_ms']} | "
                         f"{b['elapsed_ms']} | {b['queries']} | {kind} |")
    for e in errors:
        lines += ["", f"{e['case']} 的 {e['method']} 运行异常，{e['reason']}。"]
    (output/"RESULTS.md").write_text("\n".join(lines)+"\n", encoding="utf-8")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--results", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path)
    args = parser.parse_args()
    report(args.results, args.output_dir or args.results)
