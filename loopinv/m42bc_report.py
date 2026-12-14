"""Audit template ablations and generate paired development and scalability tables."""

from __future__ import annotations

import argparse
import json
import math
from pathlib import Path
from statistics import median

import z3

from . import m41, m42, m42_report, scale
from .m41_report import audit_profiles, total
from .m42bc import COUNTERS, OUTPUT, PROFILES, scale_inputs, settings
from .model import ExpressionParser
from .suites import dump, suite_label
from .templates import MAX_TRIALS


def verify_replay(loop, row: dict) -> int:
    """Re-evaluate the serialized classifier on each original fixed ICE sample."""
    if row["status"] not in ("CONSISTENT", "UNKNOWN") or bool(row["invariant"]) != (
            row["status"] == "CONSISTENT"):
        raise ValueError("invalid replay status")
    if not row["invariant"]:
        return 0
    parser = ExpressionParser(loop.names)
    expr = parser.parse(row["invariant"], "replay")

    def accepts(point):
        formula = parser.boolean(expr, tuple(z3.IntVal(x) for x in point))
        return z3.is_true(z3.simplify(formula))

    data = scale.examples(int(row["coefficient"]))
    for example in data:
        before = accepts(example.state)
        if ((example.phase == "initialization" and not before)
                or (example.phase == "exit" and before)
                or (example.next_state is not None and before and not accepts(example.next_state))):
            raise ValueError("inconsistent replay")
    return len(data)


def validate(loop, row: dict, counts) -> None:
    if row["split"] == "replay":
        counts["replay_checks"] += verify_replay(loop, row)
        if (int(row["rounds"]) or row["strengthened_from"] or int(row["linear_queries"])
                or not math.isfinite(float(row["elapsed_ms"])) or float(row["elapsed_ms"]) < 0
                or int(row["queries"]) != sum(int(row[k + "_queries"]) for k in
                                              ("generation", "selection", "verification"))):
            raise ValueError("unexpected replay statistics")
    else:
        m42_report.validate(loop, dict(row, profile=m42.PER_FIT), counts)
    mode, offsets = PROFILES[row["profile"]]
    trials = int(row["template_trials"])
    hits = int(row["template_hits"])
    guided = mode != "plain"
    if (any(not math.isfinite(float(row[k])) or float(row[k]) < 0 for k in COUNTERS)
            or not 0 <= hits <= trials <= MAX_TRIALS
            or trials > int(row["selection_queries"])
            or hits + int(row["template_timeouts"]) > trials
            or int(row["template_fallbacks"]) > 1
            or (not guided and trials) or (not offsets and int(row["offset_origins"]))
            or (mode not in ("both", "sparse") and int(row["sparse_trials"]))
            or (mode not in ("both", "directions") and int(row["direction_trials"]))
            or not int(row["branch_trials"]) <= int(row["direction_trials"]) <= trials
            or int(row["sparse_trials"]) > trials):
        raise ValueError("inconsistent template usage")
    for support in json.loads(row["supports"]):
        if not 1 <= len(support) <= 3 or not set(support) <= set(loop.names):
            raise ValueError("invalid sparse support")
    for index, deltas in json.loads(row["directions"]):
        if index < 0 or any(len(d) != len(loop.names) for d in deltas):
            raise ValueError("invalid sampled direction")


def audit(path: Path, scaling: bool) -> tuple[dict, dict]:
    config = json.loads((path / "config.json").read_text(encoding="utf-8"))
    return audit_profiles(path, config, settings(scaling), validate,
                          inputs=scale_inputs() if scaling else None)


def count(rows, key):
    return sum(int(r[key]) for r in rows)


def summary(data: dict, workers: int, scaling: bool) -> str:
    lines = ["# M4.2-B/C " + ("Scalability 对照" if scaling else "开发集对照"), "",
             f"每个输入和方法独立启动进程，最多 {workers} 个进程并行。"
             "A 使用补强和按拟合计进展，B 增加稀疏变量选择，C 增加基于转移的方向约束。"
             "+offset 另外允许从状态推导分支等式的常数项。每次限时 10 秒，最多 128 轮。", "",
             "时间按每次求解墙钟时间统计，包含未定输入。累计秒数不含进程启动、输入生成和复核。", ""]
    if scaling:
        lines += ["replay 按固定 ICE 反例检查样本一致性，full 在同一批程序上验证完整证明。"
                  "这两组沿用 4 个析取的上限。variables 是补充的变量数实验，每个维度用 5 个斜率，析取上限为 3。"
                  "三个阶段分别统计，样本一致不能计为证明。", ""]
    else:
        lines += ["| 方法 | 原版获证 | 改写获证 | 合计 | 新增 | 丢失 | 总秒数 | 线性秒数 | 查询数 | 线性轮数 | 中位 ms | P90 ms |",
                  "| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |"]
        base = {key for key, g in data.items() if g["A"]["status"] == "PROVED"}
        originals = sum(not k[2] for k in data)
        for name in PROFILES:
            rows = [g[name] for g in data.values()]
            solved = {key for key, g in data.items() if g[name]["status"] == "PROVED"}
            orig = sum(not k[2] for k in solved)
            times = sorted(float(r["elapsed_ms"]) for r in rows)
            lines.append(f"| {name} | {orig}/{originals} | {len(solved)-orig}/{len(data)-originals} | "
                         f"{len(solved)}/{len(data)} | {len(solved-base)} | {len(base-solved)} | "
                         f"{total(rows):.2f} | {total(rows,'linear_ms'):.2f} | {count(rows,'queries')} | "
                         f"{count(rows,'linear_rounds')} | {median(times):.1f} | {times[(9*len(times)-1)//10]:.1f} |")
        lines += ["", "新增、丢失均与同轮 A 逐输入比较。", ""]
    lines += ["## 各组求解结果", "",
              "| 分组 | 方法 | 成功 | 秒数 | 线性秒数 | 查询数 | 进入线性阶段 | 模板尝试 | 模板拟合成功 | 局部超时 | 有推导原点的输入 |",
              "| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |"]
    for split in dict.fromkeys(k[0] for k in data):
        for name in PROFILES:
            rows = [g[name] for k, g in data.items() if k[0] == split]
            successful = sum(r["status"] in ("PROVED", "CONSISTENT") for r in rows)
            entered = sum(int(r["linear_queries"]) > 0 for r in rows)
            origins = sum(int(r["offset_origins"]) > 0 for r in rows)
            lines.append(f"| {suite_label(split)} | {name} | {successful}/{len(rows)} | {total(rows):.2f} | "
                         f"{total(rows,'linear_ms'):.2f} | {count(rows,'queries')} | {entered} | "
                         f"{count(rows,'template_trials')} | {count(rows,'template_hits')} | "
                         f"{count(rows,'template_timeouts')} | {origins} |")
    if scaling:
        lines += ["", "## 各宽度的中位耗时（毫秒）", "",
                  "replay 和 full 的宽度是入口、出口各自的原子数。variables 的宽度是循环变量总数。", "",
                  "| 阶段 | 宽度 | " + " | ".join(PROFILES) + " |", "| --- | ---: |" + " ---: |"*len(PROFILES)]
        for split, width in dict.fromkeys(k[:2] for k in data):
            group = [g for k, g in data.items() if k[:2] == (split, width)]
            cells = [f"{median(float(g[name]['elapsed_ms']) for g in group):.1f}" for name in PROFILES]
            lines.append(f"| {split} | {width} | " + " | ".join(cells) + " |")
    changed = [(key, g) for key, g in data.items() if len({r["status"] for r in g.values()}) > 1]
    if not changed:
        return "\n".join([*lines, "", "所有方法在相同输入上的判定一致。", ""])
    lines += ["", "## 逐输入判定差异", "",
              "| 分组 | 程序或宽度 | 系数或参数 | " + " | ".join(PROFILES) + " |",
              "| --- | --- | ---: |" + " --- |"*len(PROFILES)]
    for (split, case, k), g in changed:
        cells = [g[p]["stop"] or g[p]["status"] for p in PROFILES]
        lines.append(f"| {suite_label(split)} | {case} | {k or '原版'} | " + " | ".join(cells) + " |")
    return "\n".join(lines) + "\n"


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--results", type=Path, default=OUTPUT)
    parser.add_argument("--output-dir", type=Path, default=OUTPUT)
    parser.add_argument("--scale", action="store_true")
    args = parser.parse_args()
    suite = "scale" if args.scale else "dev"
    data, report = audit(args.results / suite, args.scale)
    out = args.output_dir / suite
    dump(out / "audit.json", report)
    (out / "comparison.md").write_text(summary(data, report["workers"], args.scale), encoding="utf-8")
    print(report)
