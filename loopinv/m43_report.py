"""Recheck certificates and compare matched M4.3 runs, including routing overhead."""

from __future__ import annotations

import argparse
import json
import math
from pathlib import Path
from statistics import median

from . import m41, m42bc, m42bc_report, m43
from .m41_report import audit_profiles, total
from .m42bc_report import count
from .routing import POLICIES, PROBE_ROUNDS, WINDOW
from .suites import dump, suite_label


def validate_route(row: dict) -> None:
    name = row["profile"]
    s = json.loads(row["routing"])
    if name == "sequential":
        if s != {}:
            raise ValueError("unexpected routing in sequential run")
        return
    # A global deadline can expire in pool generation before learner construction.
    if not s and row["stop"] == "global-limit" and not int(row["rounds"]):
        return
    limit = 4 if row["split"] in ("full", "replay") else m41.CLAUSES
    probes, trigger, checks, skipped = s["probes"], s["trigger"], s["checks"], s["skipped"]
    rounds = int(row["rounds"]) - int(row["linear_rounds"])
    if (s["policy"] != name or name not in POLICIES
            or not math.isfinite(s["routing_ms"]) or not 0 <= s["routing_ms"] <= float(row["elapsed_ms"])
            or trigger not in ("", "initialization", "preservation", "exit")
            or s["fallback"] not in ("", "round-cap", "no-match", "no-pool", "clause-cap")
            or not 0 <= probes <= min(rounds, PROBE_ROUNDS)
            or not 0 <= checks <= limit or not 0 <= skipped <= limit
            or (skipped and not checks) or (checks and name == "compact")
            or (trigger and name == "skip") or ((s["fallback"] or probes) and not trigger)
            or (s["last_probe"] and (not probes or s["fallback"] or int(row["linear_queries"])))
            or (s["fallback"] == "round-cap" and probes != PROBE_ROUNDS)):
        raise ValueError("inconsistent routing counters")
    events = s["events"]
    if [e[0] for e in events] != (["probe"] if trigger else []) + (["linear"] if skipped else []):
        raise ValueError("inconsistent stage transitions")
    if trigger:
        _, start, phase, clauses = events[0]
        if phase != trigger or not 0 <= clauses <= limit or not WINDOW <= start <= rounds - probes:
            raise ValueError("invalid probe event")
    if skipped:
        _, start, reason, n = events[-1]
        if (reason != "no-separator" or n != skipped or not 0 <= start <= rounds
                or (trigger and start < events[0][1] + probes)):
            raise ValueError("invalid linear shortcut")


def validate(loop, row, counts):
    validate_route(row)
    m42bc_report.validate(loop, dict(row, profile=m43.BASE), counts)


def audit(root: Path, suite: str) -> tuple[dict, dict]:
    expected, selected = m43.experiment(suite, root)
    config = json.loads((root / suite / "config.json").read_text(encoding="utf-8"))
    if suite in m43.REPEATS and (not selected or config["workers"] != 1):
        raise ValueError("invalid serial comparison")
    return audit_profiles(root / suite, config, expected, validate, selected=selected,
                          inputs=m42bc.scale_inputs() if expected["scaling"] else None)


def summary(data: dict, workers: int, suite: str) -> str:
    label = {"scale": "Scalability 对照", "dev": "开发集对照", "serial": "开发集差异复测",
             "scale-serial": "Scalability 差异复测"}[suite]
    lines = [f"# M4.3 {label}", "",
             f"每个输入和策略独立启动进程，最多并行 {workers} 个进程。沿用 M4.2-B/C 的 ABC+offset，"
             "每次 10 秒、128 轮。新增和丢失按同一输入与本轮 sequential 比较。累计时间包含未定输入，"
             "不含进程启动、数据生成和独立复核。", ""]
    if suite in m43.REPEATS:
        lines += ["只重跑主实验有判定分歧的输入。此表不能估计全量证明率。", ""]
    if suite in ("scale", "scale-serial"):
        lines += ["replay 仅检查固定样本的一致性。full 为同一组程序的完整证明，两组均允许 4 个析取。"
                  "variables 变动变量数，允许 3 个析取。", ""]
    elif suite == "dev":
        lines += ["| 策略 | 原版获证 | 改写获证 | 总证明 | 证明率 | 新增 | 丢失 | 累计秒数 | 查询 | 候选轮数 |",
                  "| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |"]
        originals = {k for k in data if not k[2]}
        base = {k for k, g in data.items() if g["sequential"]["status"] == "PROVED"}
        for p in POLICIES:
            rows = [g[p] for g in data.values()]
            proved = {k for k, g in data.items() if g[p]["status"] == "PROVED"}
            lines.append(f"| {p} | {len(proved & originals)}/{len(originals)} | "
                         f"{len(proved - originals)}/{len(data)-len(originals)} | {len(proved)}/{len(data)} | "
                         f"{len(proved)/len(data):.2%} | {len(proved-base)} | {len(base-proved)} | "
                         f"{total(rows):.2f} | {count(rows, 'queries'):,} | {count(rows, 'rounds'):,} |")
        lines += ["", "## 全开发集的阶段开销", "",
                  "进入线性合成之前的耗时包括谓词生成和普通 ICE 验证。若没有进入线性合成，全部耗时都计在这一列。", "",
                  "| 策略 | 线性前秒数 | 线性秒数 | 线性前轮数 | 线性轮数 | 生成查询 | 选解查询 | 验证查询 |",
                  "| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |"]
        for p in POLICIES:
            rows = [g[p] for g in data.values()]
            linear = total(rows, "linear_ms")
            rounds = count(rows, "linear_rounds")
            queries = [f"{count(rows, k + '_queries'):,}" for k in ("generation", "selection", "verification")]
            lines.append(f"| {p} | {total(rows)-linear:.2f} | {linear:.2f} | "
                         f"{count(rows, 'rounds')-rounds:,} | {rounds:,} | " + " | ".join(queries) + " |")
        lines.append("")
    groups = {split: [g for k, g in data.items() if k[0] == split] for split, _, _ in data}
    lines += ["## 分组求解开销", "",
              "| 分组 | 策略 | 成功 | 累计秒数 | 中位 ms | 查询 | 线性前轮数 | 线性轮数 | 线性秒数 |",
              "| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |"]
    for split, group in groups.items():
        expected = "CONSISTENT" if split == "replay" else "PROVED"
        for p in POLICIES:
            rows = [g[p] for g in group]
            ok = sum(r["status"] == expected for r in rows)
            linear = count(rows, "linear_rounds")
            lines.append(f"| {suite_label(split)} | {p} | {ok}/{len(rows)} | {total(rows):.3f} | "
                         f"{median(float(r['elapsed_ms']) for r in rows):.1f} | {count(rows,'queries'):,} | "
                         f"{count(rows,'rounds')-linear:,} | {linear:,} | {total(rows,'linear_ms'):.3f} |")
    lines += ["", "## 阶段切换", "",
              "触发、直接获证和跳转按输入计数。直接获证指最后一个经验证的候选来自小池。"
              "跳过层数按省去的符号析取槽数累计。决策耗时包含小池选解与可分性检查，已计入求解时间。", "",
              "| 分组 | 策略 | 触发 | 小池候选数 | 直接获证 | 可分性检查 | 跳转 | 跳过层数 | 决策 ms |",
              "| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |"]
    for split, group in groups.items():
        for p in POLICIES[1:]:
            stats = [json.loads(g[p]["routing"]) for g in group]
            triggered = sum(bool(s.get("trigger")) for s in stats)
            direct = sum(g[p]["status"] == "PROVED" and bool(s.get("last_probe"))
                         for g, s in zip(group, stats))
            skipped = sum(bool(s.get("skipped")) for s in stats)
            ms = sum(s.get("routing_ms", 0) for s in stats)
            probes, checks, levels = (sum(s.get(k, 0) for s in stats) for k in ("probes", "checks", "skipped"))
            lines.append(f"| {suite_label(split)} | {p} | {triggered} | {probes} | {direct} | {checks} | "
                         f"{skipped} | {levels} | {ms:.2f} |")
    if suite == "scale":
        lines += ["", "## 各宽度的候选轮数与耗时", "",
                  "每格为 5 个输入的候选轮数中位数和求解时间中位数（毫秒）。full 按入口和出口各自的原子数分组，"
                  "variables 按状态变量数分组。", "",
                  "| 分组 | 宽度 | " + " | ".join(POLICIES) + " |", "| --- | ---: |" + " ---: |"*len(POLICIES)]
        for split, width in dict.fromkeys(k[:2] for k in data if k[0] != "replay"):
            group = [g for k, g in data.items() if k[:2] == (split, width)]
            cells = [f"{median(int(g[p]['rounds']) for g in group)} / "
                     f"{median(float(g[p]['elapsed_ms']) for g in group):.1f}" for p in POLICIES]
            lines.append(f"| {split} | {width} | " + " | ".join(cells) + " |")
    lines += ["", "## 逐输入差异", "",
              "每格为判定或停机原因及候选轮数。串行复测列出全部复测输入。", "",
              "| 分组 | 程序或宽度 | 系数或参数 | " + " | ".join(POLICIES) + " |",
              "| --- | --- | ---: |" + " --- |"*len(POLICIES)]
    for (split, case, k), g in data.items():
        if suite not in m43.REPEATS and len({r["status"] for r in g.values()}) == 1:
            continue
        cells = [f"{g[p]['stop'] or g[p]['status']} / {g[p]['rounds']}" for p in POLICIES]
        lines.append(f"| {suite_label(split)} | {case} | {k or '原版'} | " + " | ".join(cells) + " |")
    return "\n".join(lines) + "\n"


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--results", type=Path, default=m43.OUTPUT)
    parser.add_argument("--output-dir", type=Path, default=m43.OUTPUT)
    parser.add_argument("--suite", choices=m43.SUITES, default="dev")
    args = parser.parse_args()
    if args.suite in m43.REPEATS and not m43.experiment(args.suite, args.results)[1]:
        parser.exit(0, "No disagreements to rerun.\n")
    data, report = audit(args.results, args.suite)
    out = args.output_dir / args.suite
    dump(out / "audit.json", report)
    (out / "comparison.md").write_text(summary(data, report["workers"], args.suite), encoding="utf-8")
    print(report)
