"""Compare Spacer and all ICE modes on verified original/shear families."""

from __future__ import annotations

import argparse
import csv
import json
import platform
from collections import Counter
from dataclasses import asdict, dataclass, fields, replace
from functools import partial
from multiprocessing import get_context
from pathlib import Path
from statistics import median

import z3

from .benchmark import metrics, read_manifest, verified_variants
from .linear import DEFAULT_BOUND, DEFAULT_SLOTS
from .model import parse_loop
from .spacer import check_safety
from .synthesis import MODES, synthesize


METHODS = (*MODES, "spacer")


@dataclass(frozen=True)
class Run:
    case: str
    expected: str
    coefficient: int | None
    method: str
    status: str
    reason: str
    elapsed_ms: float
    candidates: int | None = None
    syntax_added: int | None = None
    disjunctions_added: int | None = None
    rounds: int | None = None
    queries: int | None = None
    invariant: str = ""
    selection_ms: float | None = None
    expansions: int | None = None
    selectors: int | None = None
    replayed_examples: int | None = None
    positive: int | None = None
    negative: int | None = None
    implications: int | None = None
    linear_slots: int | None = None
    linear_rounds: int | None = None
    linear_queries: int | None = None
    linear_ms: float | None = None
    prior_expansions: int | None = None
    learned: str = ""

    @property
    def timed_out(self) -> bool:
        return self.status == "UNKNOWN" and any(
            phrase in self.reason.lower() for phrase in ("timeout", "timed out", "time budget", "canceled")
        )


def rate(count: int, total: int) -> str:
    return f"{count}/{total} ({count / total:.1%})" if total else "—"


def summarize(runs: list[Run], max_rounds: int, timeout_ms: int, *,
              independent_constants: bool = False, max_disjunctions: int = 3,
              workers: int = 1) -> str:
    originals = [run for run in runs if run.coefficient is None]
    variants = [run for run in runs if run.coefficient is not None]
    cases = [run for run in originals if run.method == METHODS[0]]
    label_counts = Counter(run.expected for run in cases)
    constants_note = ("每次合成仅使用当前输入的候选常数。" if independent_constants else
                      "每个原版及其全部改写共享候选常数的并集。")
    lines = [
        "# ICE 模式与 Spacer 对照",
        "",
        f"Python {platform.python_version()}，Z3 {z3.get_version_string()}。"
        f"每种方法对每个输入的求解预算为 {timeout_ms} ms，ICE 模式另有 {max_rounds} 轮上限。",
        f"自适应模式最多使用 {max_disjunctions} 个符号析取子句。",
        f"adaptive-linear 最多合成 {DEFAULT_SLOTS} 个新原子，系数与常数项绝对值上限 {DEFAULT_BOUND}。",
        f"每种方法评测 {len(cases)} 个原版和 {len(variants) // len(METHODS)} 个等价改写。"
        f"原版的预先参考标签为 {label_counts['valid']} 个安全、{label_counts['invalid']} 个错误、"
        f"{label_counts['unclassified']} 个未定。{constants_note}",
        "",
        *([f"原版及其改写在同一进程中串行求解，最多同时评测 {workers} 个原版组。", ""]
          if workers > 1 else []),
        "## 证明率与换元保留率",
        "",
        "保留率的分母是该方法已证明原版的全部改写。新增数统计原版未获证明、改写后获证明的输入。",
        "安全子集依据评测前的参考标签统计。破折号表示无相应样本。证明率计入全部输入，只有 `PROVED` 计入分子。",
        "",
        "| 方法 | 原版证明率 | 改写证明率 | 换元后保留 | 换元后新增 | 安全子集原版 | 安全子集改写 |",
        "| --- | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    runs_per_method = len(runs) // len(METHODS)
    timing = []
    search = []
    for method in METHODS:
        before = [run for run in originals if run.method == method]
        after = [run for run in variants if run.method == method]
        proved_originals = {run.case for run in before if run.status == "PROVED"}
        proved_variants = [run for run in after if run.status == "PROVED"]
        eligible = sum(run.case in proved_originals for run in after)
        retained = sum(run.case in proved_originals for run in proved_variants)
        safe_originals = [run for run in before if run.expected == "valid"]
        safe_variants = [run for run in after if run.expected == "valid"]
        safe_proved_before = sum(run.status == "PROVED" for run in safe_originals)
        safe_proved_after = sum(run.status == "PROVED" for run in safe_variants)
        lines.append(f"| `{method}` | {rate(len(proved_originals), len(before))} | "
                     f"{rate(len(proved_variants), len(after))} | {rate(retained, eligible)} | "
                     f"{len(proved_variants) - retained} | {rate(safe_proved_before, len(safe_originals))} | "
                     f"{rate(safe_proved_after, len(safe_variants))} |")
        after_ms = f"{median(run.elapsed_ms for run in after):.1f}" if after else "—"
        timing.append(f"| `{method}` | {median(run.elapsed_ms for run in before):.1f} | "
                      f"{after_ms} | "
                      f"{sum(run.elapsed_ms for run in before + after) / 1000:.2f} | "
                      f"{sum(run.timed_out for run in before)} / {sum(run.timed_out for run in after)} |")
        if method in MODES and after:
            search.append(f"| `{method}` | {median(run.candidates for run in after):g} | "
                          f"{median(run.syntax_added for run in after):g} | "
                          f"{median(run.disjunctions_added for run in after):g} | "
                          f"{median(run.rounds for run in after):g} | "
                          f"{median(run.queries for run in after):g} | "
                          f"{median(run.selection_ms for run in after):.1f} |")
    adaptive = [run for run in runs if run.method == "adaptive"]
    baseline = {(r.case, r.coefficient): r for r in adaptive}
    linear = [run for run in runs if run.method == "adaptive-linear"]

    def gained(run: Run) -> bool:
        return run.status == "PROVED" and baseline[run.case, run.coefficient].status != "PROVED"

    changes = []
    for title, group in (("原版", [r for r in linear if r.coefficient is None]),
                         ("改写", [r for r in linear if r.coefficient is not None])):
        old = [baseline[r.case, r.coefficient] for r in group]
        lost = sum(a.status == "PROVED" and b.status != "PROVED" for a, b in zip(old, group))
        extra_ms = sum(r.elapsed_ms for r in group) - sum(r.elapsed_ms for r in old)
        extra_queries = sum(r.queries for r in group) - sum(r.queries for r in old)
        changes.append(f"| {title} | {sum(bool(r.linear_queries) for r in group)} | "
                       f"{sum(map(gained, group))} | {lost} | {extra_ms / 1000:+.3f} | "
                       f"{extra_queries:+d} | {sum(r.linear_ms for r in group) / 1000:.3f} |")
    levels = Counter(run.expansions for run in adaptive if run.expansions is not None)
    expansion_rows = []
    for level, count in sorted(levels.items()):
        group = [run for run in adaptive if run.expansions == level]
        proved = sum(run.status == "PROVED" for run in group)
        expansion_rows.append(f"| {level} | {count} | {proved} | "
                              f"{sum(run.replayed_examples for run in group)} | "
                              f"{median(run.selectors for run in group):g} |")
    lines.extend([
        "",
        "## 求解耗时",
        "",
        "耗时包括 ICE 的谓词生成、搜索和验证，或 Spacer 的 Horn 规则构造和可达性查询。"
        "统计覆盖全部求解状态，求解计时在输入准备和等价核验完成后开始。",
        "",
        f"| 方法 | 原版中位数（ms） | 改写中位数（ms） | {runs_per_method} 项总耗时（s） | 超时数（原版 / 改写） |",
        "| --- | ---: | ---: | ---: | ---: |",
        *timing,
        "",
        "## 改写版的 ICE 搜索开销",
        "",
        "各列为全部改写的中位数。新增列只计入与此前各阶段去重后保留的候选。查询数包含生成、选择和验证。",
        "",
        "静态候选数包含显式生成的子句。自适应模式的左右选择变量单独统计。选择耗时含按需扩展和反例重放。",
        "",
        "| 模式 | 静态候选数 | 新增原子 | 显式析取 | 搜索轮数 | Z3 查询数 | 选择耗时（ms） |",
        "| --- | ---: | ---: | ---: | ---: | ---: | ---: |",
        *search,
        "",
        "## adaptive-linear 相对 adaptive 的逐输入变化",
        "",
        "线性阶段计时包含重新编码反例、求解系数和后续验证，已计入总时间。",
        "",
        "| 输入 | 进入线性阶段 | 新增证明 | 丢失证明 | 总耗时差 s | 总查询差 | 线性阶段 s |",
        "| --- | ---: | ---: | ---: | ---: | ---: | ---: |",
        *changes,
        "",
        "## adaptive 扩展分布（原版与改写合计）",
        "",
        "| 扩展次数 | 输入数 | 证明数 | 累计重放反例数 | 析取选择变量数中位数 |",
        "| ---: | ---: | ---: | ---: | ---: |",
        *expansion_rows,
        "",
        "## 逐例结果",
        "",
        "单元格显示原版状态和改写的 PROVED / VIOLATED / UNKNOWN 计数。",
        "",
        "| 样例 | 参考标签 | " + " | ".join(f"`{method}`" for method in METHODS) + " |",
        "| --- | --- | " + " | ".join("---:" for _ in METHODS) + " |",
    ])
    for case in cases:
        cells = []
        for method in METHODS:
            original = next(run for run in originals if run.case == case.case and run.method == method)
            counts = Counter(run.status for run in variants if run.case == case.case and run.method == method)
            cells.append(f"{original.status} · {counts['PROVED']}/{counts['VIOLATED']}/{counts['UNKNOWN']}")
        label = {"valid": "安全", "invalid": "错误对照", "unclassified": "未定"}[case.expected]
        lines.append(f"| `{case.case}` | {label} | " + " | ".join(cells) + " |")
    return "\n".join(lines) + "\n"


def evaluate_family(case: dict, *, manifest: Path, output: Path, coefficients: list[int],
                    max_rounds: int, timeout_ms: int, independent_constants: bool,
                    max_disjunctions: int) -> tuple[list[Run], list[dict]]:
    runs, equivalence = [], []
    name, expected = case["name"], case["expected"]
    print(f"Evaluating {name}", flush=True)
    if "original_only" in case:
        inputs = [(None, parse_loop(case["spec"]))]
    else:
        verified = list(verified_variants(manifest, case, coefficients, output, timeout_ms))
        equivalence.extend(record for _, _, record in verified)
        inputs = [(None, verified[0][1].original)]
        inputs.extend((k, checked.variant) for k, checked, _ in verified)
    constants = tuple(sorted({value for _, loop in inputs for value in loop.constants}))
    for k, loop in inputs:
        ice_input = loop if independent_constants else replace(loop, constants=constants)
        comparison = []
        for mode in MODES:
            result = synthesize(ice_input, mode=mode, max_rounds=max_rounds,
                                timeout_ms=timeout_ms, max_disjunctions=max_disjunctions)
            data = metrics(result, ice_input)
            comparison.append(Run(
                name, expected, k, mode, result.status, result.reason, result.elapsed_ms,
                candidates=data["candidates"], syntax_added=result.candidate_counts.get("syntax", 0),
                disjunctions_added=result.candidate_counts.get("disjunctive", 0),
                rounds=result.rounds, queries=data["queries"], invariant=data["invariant"],
                selection_ms=data["selection_ms"], **(result.adaptive or {}), **(result.linear or {}),
            ))
        spacer = check_safety(loop, timeout_ms)
        comparison.append(Run(name, expected, k, "spacer", spacer.status, spacer.reason,
                              spacer.elapsed_ms))
        statuses = {run.status for run in comparison}
        if ("PROVED" in statuses and ("VIOLATED" in statuses or expected == "invalid")
                or "VIOLATED" in statuses and expected == "valid"):
            raise ValueError(f"{name}, k={k}: conflicting safety results {comparison}")
        runs.extend(comparison)
    family = {r.status for r in runs}
    if {"PROVED", "VIOLATED"} <= family:
        raise ValueError(f"{name}: conflicting safety results across equivalent inputs")
    return runs, equivalence


def run_benchmark(manifest: Path, output: Path, max_rounds: int, timeout_ms: int, *,
                  independent_constants: bool = False, max_disjunctions: int = 3,
                  workers: int = 1) -> None:
    if max_rounds <= 0 or timeout_ms <= 0:
        raise ValueError("max_rounds and timeout_ms must be positive")
    if max_disjunctions < 0:
        raise ValueError("max_disjunctions must be nonnegative")
    coefficients, cases = read_manifest(manifest)
    if workers < 1:
        raise ValueError("workers must be positive")
    evaluate = partial(evaluate_family, manifest=manifest, output=output, coefficients=coefficients,
                       max_rounds=max_rounds, timeout_ms=timeout_ms,
                       independent_constants=independent_constants, max_disjunctions=max_disjunctions)
    if workers == 1:
        families = list(map(evaluate, cases))
    else:
        # Fresh Z3 context per family. Preserve input order regardless of scheduling.
        with get_context("spawn").Pool(workers, maxtasksperchild=1) as pool:
            families = list(pool.imap(evaluate, cases))
    runs = [run for group, _ in families for run in group]
    equivalence = [record for _, records in families for record in records]

    output.mkdir(parents=True, exist_ok=True)
    with (output / "results.csv").open("w", encoding="utf-8", newline="") as file:
        writer = csv.DictWriter(file, fieldnames=[field.name for field in fields(Run)])
        writer.writeheader()
        writer.writerows(dict(asdict(run), elapsed_ms=f"{run.elapsed_ms:.3f}") for run in runs)
    (output / "equivalence.json").write_text(
        json.dumps(equivalence, indent=2) + "\n", encoding="utf-8")
    summary = summarize(runs, max_rounds, timeout_ms, independent_constants=independent_constants,
                        max_disjunctions=max_disjunctions, workers=workers)
    (output / "summary.md").write_text(summary, encoding="utf-8")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", type=Path, default=Path("build/code2inv/pairs.json"))
    parser.add_argument("--output-dir", type=Path, default=Path("build/code2inv/spacer-benchmark"))
    parser.add_argument("--max-rounds", type=int, default=128)
    parser.add_argument("--timeout-ms", type=int, default=10000)
    parser.add_argument("--independent-constants", action="store_true",
                        help="use only constants from the current input for each ICE run")
    parser.add_argument("--max-disjunctions", type=int, default=3)
    parser.add_argument("--workers", type=int, default=1)
    args = parser.parse_args()
    try:
        run_benchmark(args.manifest, args.output_dir, args.max_rounds, args.timeout_ms,
                      independent_constants=args.independent_constants,
                      max_disjunctions=args.max_disjunctions, workers=args.workers)
    except (OSError, ValueError, KeyError, TypeError) as error:
        parser.exit(2, f"error: {error}\n")
    print(args.output_dir / "summary.md")


if __name__ == "__main__":
    main()
