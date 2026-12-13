"""Measure identical ICE samples and full-loop synthesis in separate fresh workers."""

from __future__ import annotations

import argparse
import csv
import json
import subprocess
import sys
from pathlib import Path
from statistics import median
from time import monotonic

from .adaptive import AdaptiveIceSearch
from .challenge import reset_loop, verify_proof
from .ice import Budget, Counterexample, IceSearch, SearchStopped
from .model import ExpressionParser, parse_loop
from .synthesis import restricted_disjunctions, syntax_atoms, synthesize

WIDTHS = (4, 8, 16, 32, 64, 128)
LEVELS = range(5)
METHODS = ("disjunctive", "adaptive")
TIMEOUT = 10000


def scale_spec(width: int, k: int) -> dict:
    """Add distinct weaker bounds. Keep the literals for fixed templates unchanged."""
    if k not in LEVELS or width < max(2, k):
        raise ValueError("invalid scale parameters")
    spec, _ = reset_loop(k)
    # x <= 0 still forces an iteration. For k=0, y0 <= 0 is inductive on its own.
    pre = ["x <= 0"] if k else ["x <= 0", "y0 <= -1"]
    post = spec["post"].split(" and ")
    for atoms, variable in ((pre, "x"), (post, "y0")):
        for n in range(2, 2 + width - len(atoms)):
            # No new integer literals as width grows.
            atoms.append(f"{variable} <= " + " + ".join(["1"] * n))
    spec.update(pre=" and ".join(pre), post=" and ".join(post))
    return spec


def examples(k: int) -> list[Counterexample]:
    # Each negative differs from a reachable exit in exactly one coordinate.
    start = (0,) + ((1,) * k if k else (-1,))
    middle = (1,) + (0,) * max(k, 1)
    end = (2,) + middle[1:]
    data = [Counterexample("initialization", start),
            Counterexample("preservation", start, middle),
            Counterexample("preservation", middle, end)]
    for j in range(1, len(end)):
        bad = list(end)
        bad[j] = 1
        data.append(Counterexample("exit", tuple(bad)))
    return data


def replay(loop, width: int, k: int, method: str) -> dict:
    budget = Budget(TIMEOUT)
    parser = ExpressionParser(loop.names)
    entry = syntax_atoms(parser, [loop.syntax.entry], budget)
    post = syntax_atoms(parser, [loop.syntax.exit], budget)
    if len(entry) != width or len(post) != width or set(entry) & set(post):
        raise ValueError("unexpected candidate dimensions")
    pool = list(entry + post)
    data = examples(k)
    search = None
    status, reason = "UNKNOWN", ""
    try:
        if method == "disjunctive":
            pool.extend(restricted_disjunctions(entry, post, budget))
            search = IceSearch(pool)
        else:
            search = AdaptiveIceSearch(pool, entry, post, max_disjunctions=4)
        for sample in data:
            budget.remaining_ms()
            search.refine(sample)
        candidate = search.select(budget)
        if candidate is None:
            raise ValueError("known realizable samples rejected")
        budget.remaining_ms()
        elapsed = (monotonic() - budget.started) * 1000

        def accepts(state):
            return all(p.holds(state) for p in candidate)

        for sample in data:
            before = accepts(sample.state)
            if ((sample.phase == "initialization" and not before)
                    or (sample.phase == "exit" and before)
                    or (sample.next_state and before and not accepts(sample.next_state))):
                raise ValueError("inconsistent learned classifier")
        status = "CONSISTENT"
    except SearchStopped as exc:
        elapsed = (monotonic() - budget.started) * 1000
        reason = str(exc)
    stats = search.statistics() if isinstance(search, AdaptiveIceSearch) else {}
    return dict(status=status, reason=reason, elapsed_ms=elapsed, rounds=None,
                queries=sum(budget.queries.values()), candidates=len(pool),
                expansions=stats.get("expansions"), selectors=stats.get("selectors"))


def worker(stage: str, width: int, k: int, method: str) -> dict:
    loop = parse_loop(scale_spec(width, k))
    if stage == "replay":
        row = replay(loop, width, k, method)
    else:
        result = synthesize(loop, mode=method, max_disjunctions=4, timeout_ms=TIMEOUT)
        stats = result.adaptive or {}
        row = dict(status=result.status, reason=result.reason, elapsed_ms=result.elapsed_ms,
                   rounds=result.rounds, queries=sum(result.queries.values()),
                   candidates=sum(result.candidate_counts.values()),
                   expansions=stats.get("expansions"), selectors=stats.get("selectors"))
    row["elapsed_ms"] = round(row["elapsed_ms"], 3)
    row["peak_mib"] = None
    if sys.platform.startswith("linux"):
        import resource
        row["peak_mib"] = round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024, 2)
    if stage == "full" and result.status == "PROVED":
        verify_proof(loop, " and ".join(p.display(loop.names) for p in result.invariant) or "True")
    return dict(stage=stage, width=width, k=k, method=method, **row)


def summarize(rows: list[dict]) -> str:
    """Use all attempts including unknowns, grouping by width over all five levels."""
    lines = ["# 析取选择器规模实验", "",
             "每个宽度汇总 0 至 4 个目标子句的所有重复。时间是所有运行的中位数，包括未完成证明的运行。"
             "固定反例阶段的成功表示与样本一致，完整求解阶段的成功表示获得证明。"
             "内存是 Linux 子进程峰值 RSS 的中位数，含解释器与 Z3。", "",
             "| 每侧原子 | 阶段 | 方法 | 成功 | 时间中位数 ms | P90 ms | 峰值 MiB | 查询中位数 |",
             "| ---: | --- | --- | ---: | ---: | ---: | ---: | ---: |"]
    for width in WIDTHS:
        for stage in ("replay", "full"):
            for method in METHODS:
                group = [r for r in rows if int(r["width"]) == width and r["stage"] == stage
                         and r["method"] == method]
                if not group:
                    continue
                ok = sum(r["status"] in ("PROVED", "CONSISTENT") for r in group)
                times = sorted(float(r["elapsed_ms"]) for r in group)
                p90 = times[(9 * len(times) - 1) // 10]
                rss = [float(r["peak_mib"]) for r in group if r["peak_mib"]]
                memory = f"{median(rss):.1f}" if rss else "—"
                queries = median(int(r["queries"]) for r in group)
                lines.append(f"| {width} | {stage} | {method} | {ok}/{len(group)} | "
                             f"{median(times):.1f} | {p90:.1f} | {memory} | {queries:g} |")
    return "\n".join(lines) + "\n"


def run(output: Path, repeat: int, resume: bool = False) -> None:
    output.mkdir(parents=True, exist_ok=True)
    path = output / "results.csv"
    completed = set()
    if resume and path.exists():
        with path.open(encoding="utf-8", newline="") as file:
            for row in csv.DictReader(file):
                completed.add((int(row["trial"]), int(row["width"]), int(row["k"]),
                               row["stage"], row["method"]))
    with path.open("a" if completed else "w", newline="", encoding="utf-8") as file:
        writer = None
        for trial in range(1, repeat + 1):
            for width in WIDTHS:
                print(f"trial={trial} width={width}", flush=True)
                for k in LEVELS:
                    for stage in ("replay", "full"):
                        for method in METHODS if (trial + k) % 2 else METHODS[::-1]:
                            if (trial, width, k, stage, method) in completed:
                                continue
                            command = [sys.executable, "-m", "loopinv.scale", "--worker",
                                       stage, str(width), str(k), method]
                            row = json.loads(subprocess.check_output(command, text=True))
                            row["trial"] = trial
                            if writer is None:
                                writer = csv.DictWriter(file, fieldnames=row.keys())
                                if not completed:
                                    writer.writeheader()
                            writer.writerow(row)
                            file.flush()
    with path.open(encoding="utf-8", newline="") as file:
        report = summarize(list(csv.DictReader(file)))
    (output / "summary.md").write_text(report, encoding="utf-8")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", type=Path, default=Path("build/b1/scale"))
    parser.add_argument("--repeat", type=int, default=1)
    parser.add_argument("--resume", action="store_true", help="reuse completed rows of this same experiment")
    parser.add_argument("--worker", nargs=4, help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.worker:
        stage, width, k, method = args.worker
        print(json.dumps(worker(stage, int(width), int(k), method)))
    elif args.repeat < 1:
        parser.error("--repeat must be positive")
    else:
        run(args.output_dir, args.repeat, args.resume)
