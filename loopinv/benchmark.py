"""Run all synthesis modes on verified original/variant pairs."""

from __future__ import annotations

import argparse
import csv
import json
import platform
from collections import Counter
from dataclasses import dataclass, replace
from pathlib import Path
from statistics import median
from typing import Iterator

import z3

from .model import Loop, read_spec
from .shear import Shear, VerifiedVariant, generate_verified
from .synthesis import MODES, Result, synthesize


@dataclass(frozen=True)
class PairResult:
    case: str
    expected: str
    coefficient: int
    mode: str
    original: Result
    variant: Result


def metrics(result: Result, loop: Loop) -> dict:
    return {
        "status": result.status,
        "reason": result.reason,
        "invariant": ("" if result.invariant is None else
                      " and ".join(p.display(loop.names) for p in result.invariant) or "True"),
        "candidates": sum(result.candidate_counts.values()),
        "rounds": result.rounds,
        **{f"{phase}_queries": count for phase, count in result.queries.items()},
        "queries": sum(result.queries.values()),
        "elapsed_ms": round(result.elapsed_ms, 2),
        "selection_ms": round(result.selection_ms, 3),
        "expansions": (result.adaptive or {}).get("expansions"),
        "selectors": (result.adaptive or {}).get("selectors"),
        "replayed_examples": (result.adaptive or {}).get("replayed_examples"),
        **{key: (result.linear or {}).get(key) for key in
           ("linear_slots", "linear_rounds", "linear_queries", "linear_ms", "prior_expansions", "learned")},
    }


def summarize(results: list[PairResult], max_rounds: int, timeout_ms: int,
              max_disjunctions: int = 3) -> str:
    evaluated = [pair for pair in results if pair.expected != "invalid"]
    counts = Counter(pair.expected for pair in results if pair.mode == MODES[0])
    lines = [
        "# 等价换元对照评测",
        "",
        f"环境为 Python {platform.python_version()} 和 Z3 {z3.get_full_version()}。"
        f"各模式使用 ICE，每次合成最多 {max_rounds} 轮、{timeout_ms} 毫秒。",
        f"自适应模式最多使用 {max_disjunctions} 个符号析取子句。",
        f"共核验 {sum(counts.values())} 对程序，其中 {counts['valid']} 对为已知正确断言，"
        f"{counts['invalid']} 对为错误断言对照，{counts['unclassified']} 对参考判定未定。"
        "每对的四项等价性反例查询均为 `unsat`。",
        "每对原版和改写版共享两版候选常数的并集。原版计数按程序对统计。",
        "",
        "## 配对结果",
        "",
        "| 模式 | 两版均证明 | 仅原版证明 | 仅改写版证明 | 两版均 UNKNOWN | 改写版证明率 | 改写版查询数中位数 | 改写版耗时中位数（ms） |",
        "| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    for mode in MODES:
        pairs = [pair for pair in evaluated if pair.mode == mode]
        outcomes = Counter((pair.original.status, pair.variant.status) for pair in pairs)
        query_counts = [sum(pair.variant.queries.values()) for pair in pairs]
        median_queries = f"{median(query_counts):g}" if query_counts else "—"
        elapsed = f"{median(pair.variant.elapsed_ms for pair in pairs):.1f}" if pairs else "—"
        proved = outcomes["PROVED", "PROVED"] + outcomes["UNKNOWN", "PROVED"]
        rate = f"{proved}/{len(pairs)} ({proved / len(pairs):.1%})" if pairs else "—"
        lines.append(f"| `{mode}` | {outcomes['PROVED', 'PROVED']} | "
                     f"{outcomes['PROVED', 'UNKNOWN']} | {outcomes['UNKNOWN', 'PROVED']} | "
                     f"{outcomes['UNKNOWN', 'UNKNOWN']} | {rate} | {median_queries} | {elapsed} |")

    lines.extend((
        "",
        "## 分样例结果",
        "",
        "各模式单元格显示原版和改写版的 `PROVED` 次数。",
        "",
        "| 样例 | 断言 | 配对数 | " + " | ".join(f"`{mode}` 原版 / 改写" for mode in MODES) + " |",
        "| --- | --- | ---: | " + " | ".join("---:" for _ in MODES) + " |",
    ))
    for name in dict.fromkeys(pair.case for pair in results):
        case = [pair for pair in results if pair.case == name]
        expected = {"valid": "正确", "invalid": "错误对照", "unclassified": "未定"}[case[0].expected]
        counts_by_mode = []
        for mode in MODES:
            pairs = [pair for pair in case if pair.mode == mode]
            original = sum(pair.original.status == "PROVED" for pair in pairs)
            variant = sum(pair.variant.status == "PROVED" for pair in pairs)
            counts_by_mode.append(f"{original} / {variant}")
        lines.append(f"| `{name}` | {expected} | {len(case) // len(MODES)} | "
                     + " | ".join(counts_by_mode) + " |")

    guard_by_pair = {(pair.case, pair.coefficient): pair.variant for pair in evaluated
                     if pair.mode == "guard"}
    branch_by_pair = {(pair.case, pair.coefficient): pair.variant for pair in evaluated
                      if pair.mode == "guard-branch"}
    if guard_by_pair:
        lines.extend((
            "",
            "## 分支边界的配对开销",
            "",
            "统计排除错误断言对照后的改写版。查询增量为 `guard-branch` 减去同一改写的 `guard`，"
            "然后按样例取中位数。",
            "",
            "| 样例 | `guard` 证明数 | `guard-branch` 证明数 | 生成查询增量 | 总查询增量 |",
            "| --- | ---: | ---: | ---: | ---: |",
        ))
        for name in dict.fromkeys(pair.case for pair in evaluated):
            comparisons = [(before, branch_by_pair[key]) for key, before in guard_by_pair.items()
                           if key[0] == name]
            proven_before = sum(before.status == "PROVED" for before, _ in comparisons)
            proven_after = sum(after.status == "PROVED" for _, after in comparisons)
            extra_generation = median(after.queries["generation"] - before.queries["generation"]
                                      for before, after in comparisons)
            extra_total = median(sum(after.queries.values()) - sum(before.queries.values())
                                 for before, after in comparisons)
            lines.append(f"| `{name}` | {proven_before} | {proven_after} | "
                         f"{extra_generation:+g} | {extra_total:+g} |")

    invalid = [pair for pair in results if pair.expected == "invalid"]
    if invalid:
        unknowns = sum(result.status == "UNKNOWN" for pair in invalid
                       for result in (pair.original, pair.variant))
        lines += ["", f"错误断言对照的 {2 * len(invalid)} 次运行中有 {unknowns} 次返回 `UNKNOWN`。"]
    return "\n".join(lines) + "\n"


def read_manifest(manifest: Path) -> tuple[list[int], list[dict]]:
    configuration = read_spec(manifest)
    coefficients = configuration.get("coefficients")
    cases = configuration.get("cases")
    if (not isinstance(coefficients, list) or not coefficients
            or any(type(k) is not int or k == 0 for k in coefficients)
            or len(coefficients) != len(set(coefficients))):
        raise ValueError("Manifest coefficients must be distinct nonzero integers")
    if (not isinstance(cases, list) or not cases
            or any(not isinstance(case, dict) for case in cases)):
        raise ValueError("Manifest requires a nonempty list of case objects")
    names = set()
    for case in cases:
        name, expected = case["name"], case["expected"]
        if (not isinstance(name, str) or not name.isascii() or not name.isidentifier()
                or name in names):
            raise ValueError("Case names must be distinct ASCII identifiers")
        if expected not in ("valid", "invalid", "unclassified"):
            raise ValueError(f"{name}: expected must be valid, invalid, or unclassified")
        names.add(name)
    return coefficients, cases


def verified_variants(manifest: Path, case: dict, coefficients: list[int], output: Path,
                      timeout_ms: int) -> Iterator[tuple[int, VerifiedVariant, dict]]:
    name = case["name"]
    source = manifest.parent / case.get("input", manifest.name)
    spec = case["spec"] if "spec" in case else read_spec(source)
    variants = output / "variants"
    variants.mkdir(parents=True, exist_ok=True)
    for k in coefficients:
        shear = Shear(case["target"], case["source"], k, case["new_name"])
        checked = generate_verified(spec, shear, timeout_ms)
        variant_path = variants / f"{name}_k{k:+d}.json"
        if variant_path.resolve() == source.resolve():
            raise ValueError(f"{name}: variant path would replace its input")
        if variant_path.exists() and variant_path.samefile(source):
            raise ValueError(f"{name}: variant and input refer to the same file")
        variant_path.write_text(json.dumps(checked.spec, indent=2) + "\n", encoding="utf-8")
        record = {"case": name, "coefficient": k, "input": case.get("input", manifest.name + "#" + name),
                  "variant": variant_path.relative_to(output).as_posix(), "queries": checked.checks}
        yield k, checked, record


def run_benchmark(manifest: Path, output: Path, max_rounds: int, timeout_ms: int,
                  max_disjunctions: int = 3) -> None:
    if max_rounds <= 0 or timeout_ms <= 0:
        raise ValueError("max_rounds and timeout_ms must be positive")
    if max_disjunctions < 0:
        raise ValueError("max_disjunctions must be nonnegative")
    coefficients, cases = read_manifest(manifest)
    pair_results = []
    equivalence = []
    rows = []
    for case in cases:
        if "original_only" in case:
            continue
        name, expected = case["name"], case["expected"]
        for k, checked, record in verified_variants(manifest, case, coefficients, output, timeout_ms):
            equivalence.append(record)
            common = tuple(sorted(set(checked.original.constants) | set(checked.variant.constants)))
            original = replace(checked.original, constants=common)
            variant = replace(checked.variant, constants=common)
            for mode in MODES:
                before = synthesize(original, mode=mode, max_rounds=max_rounds, timeout_ms=timeout_ms,
                                    max_disjunctions=max_disjunctions)
                after = synthesize(variant, mode=mode, max_rounds=max_rounds, timeout_ms=timeout_ms,
                                    max_disjunctions=max_disjunctions)
                if expected == "invalid" and "PROVED" in (before.status, after.status):
                    raise ValueError(f"{name}, k={k}, {mode}: proved a known false assertion")
                pair_results.append(PairResult(name, expected, k, mode, before, after))
                row = {"case": name, "expected": expected, "coefficient": k, "mode": mode,
                       "shared_constants": " ".join(map(str, common))}
                for prefix, result, loop in (("original", before, original), ("variant", after, variant)):
                    row.update({f"{prefix}_{key}": value for key, value in metrics(result, loop).items()})
                rows.append(row)

    if not rows:
        raise ValueError("no shear pairs, use loopinv.spacer_benchmark for original-only inputs")
    with (output / "results.csv").open("w", encoding="utf-8", newline="") as file:
        writer = csv.DictWriter(file, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    (output / "equivalence.json").write_text(
        json.dumps(equivalence, indent=2) + "\n", encoding="utf-8")
    summary = summarize(pair_results, max_rounds, timeout_ms, max_disjunctions)
    (output / "summary.md").write_text(summary, encoding="utf-8")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", type=Path, default=Path("benchmarks/pairs.json"))
    parser.add_argument("--output-dir", type=Path, default=Path("build/benchmark"))
    parser.add_argument("--max-rounds", type=int, default=128)
    parser.add_argument("--timeout-ms", type=int, default=10000)
    parser.add_argument("--max-disjunctions", type=int, default=3)
    args = parser.parse_args()
    try:
        run_benchmark(args.manifest, args.output_dir, args.max_rounds, args.timeout_ms,
                      args.max_disjunctions)
    except (OSError, ValueError, KeyError, TypeError) as error:
        parser.exit(2, f"error: {error}\n")
    print(args.output_dir / "summary.md")


if __name__ == "__main__":
    main()
