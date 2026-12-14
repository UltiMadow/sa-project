"""Produce paired M3.3 comparisons for B1 or a single development suite."""

from __future__ import annotations

import argparse
from pathlib import Path
from statistics import median

from .b1_audit import load_rows
from .spacer_benchmark import METHODS
from .suites import DEV, suite_label


def overlap(rows: dict) -> list[str]:
    lines = [
        "## adaptive-linear 与 Spacer 的逐输入交集", "",
        "最后两列只统计 adaptive-linear 的线性阶段，按该次是否获得证明分组。", "",
        "| 输入 | 均证明 | 仅 adaptive-linear | 仅 Spacer | 均未证明 | 获证组线性阶段 s | 未获证组线性阶段 s |",
        "| --- | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    for key, title in ((None, "全部"), (False, "原版"), (True, "改写")):
        inputs = {(n, k) for n, k, _ in rows if key is None or bool(k) == key}
        if not inputs:
            continue
        ice = {i for i in inputs if rows[(*i, "adaptive-linear")]["status"] == "PROVED"}
        spacer = {i for i in inputs if rows[(*i, "spacer")]["status"] == "PROVED"}
        seconds = [sum(float(rows[(*i, "adaptive-linear")]["linear_ms"]) for i in group) / 1000
                   for group in (ice, inputs - ice)]
        lines.append(f"| {title} | {len(ice & spacer)} | {len(ice - spacer)} | {len(spacer - ice)} | "
                     f"{len(inputs - ice - spacer)} | {seconds[0]:.3f} | {seconds[1]:.3f} |")
    return [*lines, ""]


def summarize(results: Path, single: str | None = None) -> str:
    if single:
        single = suite_label(single)
    splits = ({single: load_rows(results / "results.csv")} if single else
              {s: load_rows(results / s / "results.csv") for s in DEV})
    combined = {}
    costs, changes = [], []
    for split, rows in splits.items():
        inputs = sorted({(name, k) for name, k, _ in rows})
        expected = {(n, k, m) for n, k in inputs for m in METHODS}
        if not inputs or rows.keys() != expected:
            raise ValueError(f"incomplete run for {split}")
        if combined.keys() & rows.keys():
            raise ValueError(f"overlapping inputs in {split}")
        combined.update(rows)
        for name, k in inputs:
            a = rows[name, k, "adaptive"]
            b = rows[name, k, "adaptive-linear"]
            if (b["status"] == "PROVED") != (a["status"] == "PROVED"):
                delta = "新增" if b["status"] == "PROVED" else "丢失"
                changes.append(f"| {name} | {k or '原版'} | {delta} | {b['linear_rounds']} | "
                               f"{b['linear_queries']} | {float(b['linear_ms']):.1f} | "
                               f"`{b['learned']}` |")
        for key, title in ((None, "全部"), (False, "原版"), (True, "改写")):
            group = [(n, k) for n, k in inputs if key is None or bool(k) == key]
            if not group:
                continue
            baseline = [rows[n, k, "adaptive"] for n, k in group]
            current = [rows[n, k, "adaptive-linear"] for n, k in group]
            entered = sum(int(r["linear_queries"]) > 0 for r in current)
            gained = sum(a["status"] != "PROVED" and b["status"] == "PROVED"
                         for a, b in zip(baseline, current))
            lost = sum(a["status"] == "PROVED" and b["status"] != "PROVED"
                       for a, b in zip(baseline, current))
            delta_ms = sum(float(b["elapsed_ms"]) - float(a["elapsed_ms"])
                           for a, b in zip(baseline, current))
            delta_q = sum(int(b["queries"]) - int(a["queries"]) for a, b in zip(baseline, current))
            linear_ms = sum(float(b["linear_ms"]) for b in current)
            linear_q = sum(int(b["linear_queries"]) for b in current)
            costs.append(f"| {split} | {title} | {entered}/{len(group)} | {gained} | {lost} | "
                         f"{delta_ms / 1000:+.3f} | {delta_q:+d} | {linear_ms / 1000:.3f} | {linear_q} |")

    tables = []
    groups = list(splits.items())
    if not single:
        groups.append(("总计", combined))
    for split, group in groups:
        for method in METHODS:
            runs = [r for r in group.values() if r["method"] == method]
            before = [r for r in runs if not r["coefficient"]]
            after = [r for r in runs if r["coefficient"]]
            proved = {r["case"] for r in before if r["status"] == "PROVED"}
            kept = [r for r in after if r["case"] in proved]
            times = sorted(float(r["elapsed_ms"]) for r in runs)
            p90 = times[(9 * len(times) - 1) // 10]
            queries = sum(int(r["queries"]) for r in runs) if method != "spacer" else "—"
            tables.append(f"| {split} | {method} | {len(proved)}/{len(before)} | "
                          f"{sum(r['status'] == 'PROVED' for r in after)}/{len(after)} | "
                          f"{sum(r['status'] == 'PROVED' for r in kept)}/{len(kept)} | "
                          f"{sum(r['status'] == 'PROVED' for r in runs)} | "
                          f"{sum(r['status'] == 'VIOLATED' for r in runs)} | "
                          f"{sum(r['status'] == 'UNKNOWN' for r in runs)} | {sum(times)/1000:.3f} | "
                          f"{median(times):.1f} | {p90:.1f} | {queries} |")
    scope = "原版及改写的分母包含全部输入。" if single else "原版及改写的分母包含错误程序。"
    return "\n".join([
        f"# {single} 逐项对照" if single else "# M3.3 开发集逐项对照", "",
        scope + "保留率仅统计该方法已证明原版的可用改写。"
        "每种方法每输入运行一次，耗时含全部状态，P90 按上取整秩计算。总计仅反映这批输入的工作量。", "",
        "| 组 | 方法 | 原版 | 改写 | 保留 | 获证 | 报错 | 未定 | 总秒数 | 中位 ms | P90 ms | ICE 查询 |",
        "| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
        *tables, "", "## 相对 adaptive 的变化", "",
        "每项按同一程序及系数配对。差值取 adaptive-linear 减去 adaptive。"
        "线性阶段从检查短错误路径开始计时，包含之后的选择和验证，已计入总开销。", "",
        "| 组 | 输入 | 进入新阶段 | 新增 | 丢失 | 耗时差 s | 查询差 | 新阶段 s | 新阶段查询 |",
        "| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |", *costs, "",
        *(overlap(combined) if single else []),
        "## 证明变化及拟合结果", "",
        "| 程序 | 系数 | 变化 | 新阶段轮数 | 新阶段查询 | 新阶段 ms | 新关系 |",
        "| --- | ---: | --- | ---: | ---: | ---: | --- |", *changes, "",
    ])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--results", type=Path, default=Path("build/m33-dev"))
    parser.add_argument("--single", help="single suite name, reading RESULTS/results.csv")
    args = parser.parse_args()
    (args.results / "comparison.md").write_text(summarize(args.results, args.single), encoding="utf-8")
