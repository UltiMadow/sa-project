"""Audit M4.2-A proofs and inductive starting points, then compare matched runs."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from statistics import median

import z3

from .m41 import MANIFESTS, TIMEOUT_MS
from .m41_report import audit_profiles, total, validate_row
from .m42 import FOLLOWUP, OUTPUT, PER_FIT, PROFILES, experiment
from .congruence import InvariantParser
from .model import Loop
from .strengthen import MAX_EXTRA_ROUNDS, MAX_PER_ATTEMPT
from .suites import dump, suite_label


def verify_base(loop: Loop, base: str) -> None:
    """Check the saved conjunction is inductive and still admits an unsafe exit."""
    parser = InvariantParser(loop.names)
    expr = parser.parse(base, "strengthened_from")
    now, later = (parser.boolean(expr, state) for state in (loop.state, loop.next_state))
    checks = [z3.And(loop.precondition, z3.Not(now)),
              z3.And(now, loop.guard, loop.transition, z3.Not(later)),
              z3.And(now, loop.exit_condition, z3.Not(loop.postcondition))]
    for query, expected in zip(checks, (z3.unsat, z3.unsat, z3.sat)):
        solver = z3.Solver()
        solver.set(timeout=TIMEOUT_MS)
        solver.add(query)
        if solver.check() != expected:
            raise ValueError("invalid inductive starting point")


def validate(loop: Loop, row: dict, counts: dict) -> None:
    per_fit = row["profile"] == PER_FIT
    policy, active = PROFILES["staged+A" if per_fit else row["profile"]]
    validate_row(dict(row, profile=policy), TIMEOUT_MS)
    attempts, extra, exhausted, capped = (int(row[k]) for k in
                                         ("attempts", "extra_rounds", "exhausted", "capped"))
    base = row["strengthened_from"]
    linear = int(row["linear_rounds"])
    phases = [int(row[f"{key}_queries"]) for key in ("generation", "selection", "verification")]
    if min(phases) < 0 or sum(phases) != int(row["queries"]):
        raise ValueError("query count mismatch")
    if (not 0 <= extra <= min(linear, MAX_EXTRA_ROUNDS, attempts * MAX_PER_ATTEMPT)
            or min(exhausted, capped, attempts) < 0 or attempts > linear - extra
            or attempts - exhausted - capped not in (0, 1)
            or (not active and attempts)
            or (policy == "staged" and attempts > int(row["inductive"]))
            or (per_fit and int(row["inductive"]) > linear - extra)
            or (row["status"] == "PROVED" and attempts - exhausted - capped != int(bool(base)))):
        raise ValueError("invalid strengthening counters")
    if base:
        if not extra or not row["invariant"].startswith(base + " and "):
            raise ValueError("proof does not extend its starting point")
        verify_base(loop, base)
        counts["base_queries"] += 3
        counts["strengthened_proofs"] += 1


def audit(results: Path, changes_from: Path | None = None) -> tuple[dict, dict]:
    config = json.loads((results / "config.json").read_text(encoding="utf-8"))
    expected, selected = experiment(changes_from, PER_FIT in config["profiles"])
    if ("changes_from_sha256" in config) != (selected is not None):
        raise ValueError("supply --changes-from only when checking a repeat")
    return audit_profiles(results, config, expected, validate, selected=selected)


def count(rows: list, field: str) -> int:
    return sum(int(row[field]) for row in rows)


def summarize(data: dict, workers: int) -> str:
    followup = PER_FIT in next(iter(data.values()))
    names = FOLLOWUP if followup else tuple(PROFILES)
    contrasts = (("staged", "staged+A"), ("staged+A", PER_FIT), ("staged", PER_FIT)) if followup else (
        ("full", "full+A"), ("staged", "staged+A"), ("full", "staged+A"))
    execution = "串行运行" if workers == 1 else f"最多 {workers} 个进程并行"
    lines = [
        "# M4.2-A 配对评测", "",
        f"每次求解使用新进程，{execution}。每次预算为 10 秒和 128 轮。"
        "full 使用完整预算，staged 在进入线性阶段 1 秒和 3 秒时检查进展，通过后可用完剩余时间。"
        "+A 开启归纳不变量补强。累计时间包含未获证的运行。"
        + ("staged+A-once 对同一次拟合及其后续补强只计一次归纳进展。" if followup else ""), "",
        "| 数据集 | 方法 | 原版获证 | 改写获证 | 合计 | 总秒数 | 线性秒数 | 中位 ms | P90 ms | 查询数 |",
        "| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    deltas, costs, uses, changes = [], [], [], []
    for split in (*MANIFESTS, "全部"):
        group = {k: g for k, g in data.items() if split == "全部" or k[0] == split}
        if not group:
            continue
        solved = {}
        for name in names:
            active = name == PER_FIT or PROFILES[name][1]
            rows = [g[name] for g in group.values()]
            solved[name] = p = {k for k, g in group.items() if g[name]["status"] == "PROVED"}
            no = sum(not k[2] for k in group)
            po = sum(not k[2] for k in p)
            times = sorted(float(r["elapsed_ms"]) for r in rows)
            originals = f"{po}/{no}" if no else "—"
            variants = f"{len(p)-po}/{len(rows)-no}" if len(rows) > no else "—"
            lines.append(f"| {suite_label(split)} | {name} | {originals} | {variants} | "
                         f"{len(p)}/{len(rows)} | {total(rows):.2f} | {total(rows,'linear_ms'):.2f} | "
                         f"{median(times):.1f} | {times[(9*len(times)-1)//10]:.1f} | "
                         f"{count(rows,'queries')} |")
            if split == "全部":
                costs.append(f"| {name} | {count(rows,'linear_rounds')} | {count(rows,'linear_queries')} | "
                             f"{count(rows,'generation_queries')} | {count(rows,'selection_queries')} | "
                             f"{count(rows,'verification_queries')} | {total(rows,'selection_ms'):.2f} |")
            if active:
                used = sum(int(r["attempts"]) > 0 for r in rows)
                successful = sum(bool(r["strengthened_from"]) for r in rows)
                uses.append(f"| {suite_label(split)} | {name} | {used} | {count(rows,'attempts')} | "
                            f"{count(rows,'extra_rounds')} | {count(rows,'exhausted')} | "
                            f"{count(rows,'capped')} | {successful} |")
        for old, new in contrasts:
            a, b = ([g[name] for g in group.values()] for name in (old, new))
            saved = total(a) - total(b)
            ratio = f"{saved / total(a):.1%}".replace("-0.0%", "0.0%") if total(a) else "—"
            seconds = f"{saved:+.2f}" if abs(saved) >= 0.005 else "0.00"
            deltas.append(f"| {suite_label(split)} | {old} → {new} | {len(solved[new]-solved[old])} | "
                          f"{len(solved[old]-solved[new])} | {seconds} | {ratio} | "
                          f"{count(a,'queries')-count(b,'queries'):+d} |")
    for (split, name, k), group in data.items():
        if len({r["status"] for r in group.values()}) > 1:
            cells = [f"{r['stop'] or r['status']} · {float(r['linear_ms']):.0f}" for r in group.values()]
            changes.append(f"| {suite_label(split)} | {name} | {k or '原版'} | " + " | ".join(cells) + " |")
    return "\n".join([
        *lines, "", "## 逐输入证明变化与节省量", "",
        "| 数据集 | 对照 | 新增 | 丢失 | 节省秒数 | 节省比例 | 减少查询 |",
        "| --- | --- | ---: | ---: | ---: | ---: | ---: |", *deltas, "",
        "## 本轮开销", "",
        "| 方法 | 线性候选轮数 | 线性阶段查询 | 生成查询 | 选择查询 | 验证查询 | 选择耗时 s |",
        "| --- | ---: | ---: | ---: | ---: | ---: | ---: |", *costs, "",
        "## 补强与回退", "",
        "直接获证统计最终证明由补强产生的输入，包含对照组也能证明的输入。"
        "尝试次数统计进入补强的次数，一次尝试可以验证多个候选。", "",
        "| 数据集 | 方法 | 触发输入 | 尝试次数 | 补强候选 | 池内无解回退 | 达轮数上限回退 | 直接获证 |",
        "| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |", *uses, "",
        "## 至少两组判定不同的输入", "",
        "单元格给出判定或停止原因，以及线性阶段毫秒数。", "",
        "| 数据集 | 程序 | 系数 | " + " | ".join(names) + " |",
        "| --- | --- | ---: |" + " --- |" * len(names), *changes, "",
    ])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--results", type=Path, default=OUTPUT)
    parser.add_argument("--output-dir", type=Path, default=OUTPUT)
    parser.add_argument("--changes-from", type=Path)
    args = parser.parse_args()
    if args.changes_from:
        source = json.loads((args.changes_from / "config.json").read_text(encoding="utf-8"))
        if not experiment(args.changes_from, PER_FIT in source["profiles"])[1]:
            parser.exit(0, "No disagreements to rerun.\n")
    data, report = audit(args.results, args.changes_from)
    dump(args.output_dir / "audit.json", report)
    table = summarize(data, report["workers"])
    if args.changes_from:
        table = table.replace("# M4.2-A 配对评测", "# M4.2-A 原实验判定存在差异的输入复测", 1)
    (args.output_dir / "comparison.md").write_text(table, encoding="utf-8")
    print(report)
