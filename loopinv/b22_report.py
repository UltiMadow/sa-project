"""Check all B2.2 certificates and generate the eleven-way paired comparison."""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import math
from collections import Counter
from pathlib import Path
from statistics import median

from . import golem
from .b1_audit import load_rows
from .b22 import ADDED, MANIFEST, MAX_ROUNDS, OUTPUT, SENSITIVITY, TIMEOUT_MS, inputs
from .benchmark import read_manifest
from .challenge import verify_proof
from .shear import FORMULAS
from .spacer_benchmark import METHODS, Run, rate
from .suites import LAM4INV_DEV, dump

ALL = (*METHODS, *ADDED)
LABEL = {"ice-dt": "ICE-DT-penalty（复现）", "golem": "Golem", "spacer": "Z3 Spacer"}


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def load(results: Path, with_time_only: bool = False) -> tuple[dict, dict]:
    # A CHC interpretation may contain a large number of let bindings.
    csv.field_size_limit(16 * 1024 * 1024)
    baseline = results / "existing"
    table = baseline / "results.csv"
    rows = load_rows(table)
    if {m for _, _, m in rows} != set(METHODS):
        raise ValueError("unexpected original methods")
    summary = (baseline / "summary.md").read_text(encoding="utf-8")
    if any(s not in summary for s in (f"{TIMEOUT_MS} ms", f"{MAX_ROUNDS} 轮", "仅使用当前输入")):
        raise ValueError("incompatible original budget or constants")
    hashes = {"existing": sha(table)}
    workers = None
    for method in ((*ADDED, SENSITIVITY) if with_time_only else ADDED):
        info = json.loads((results / method / "config.json").read_text(encoding="utf-8"))
        table = results / method / "results.csv"
        hashes[method] = sha(table)
        if (info["method"] != method or info["timeout_ms"] != TIMEOUT_MS
                or info["manifest_sha256"] != sha(MANIFEST) or info["csv_sha256"] != hashes[method]
                or (workers is not None and info["workers"] != workers)
                or f"Python {info['python']}，Z3 {info['z3']}" not in summary):
            raise ValueError(f"version, input, budget or results mismatch for {method}")
        workers = info["workers"]
        if method == "golem" and (info["binary_sha256"] != golem.EXECUTABLE_SHA256
                                  or info["engine"] != "spacer" or not info["validate"]):
            raise ValueError("wrong Golem settings")
        cap = None if method == SENSITIVITY else MAX_ROUNDS
        if method in ("ice-dt", SENSITIVITY) and (
                info["max_rounds"] != cap or info["algorithm"] != "ICE-DT-penalty"
                or info["teacher_bounds"] != [2, 5, 10, None]):
            raise ValueError("wrong ICE-DT settings")
        group = load_rows(table)
        if {m for _, _, m in group} != {method}:
            raise ValueError(f"unexpected method in {table}")
        rows.update(group)
    if (workers < 1 or (workers == 1 and "最多同时评测" in summary)
            or (workers > 1 and f"最多同时评测 {workers} 个原版组" not in summary)):
        raise ValueError("worker count mismatch")
    return rows, dict(workers=workers, timeout_ms=TIMEOUT_MS, manifest_sha256=sha(MANIFEST),
                      results_sha256=hashes)


def check_rows(rows: dict, equivalence: list[dict], with_time_only: bool = False) -> dict:
    coefficients, cases = read_manifest(MANIFEST)
    methods = (*ALL, SENSITIVITY) if with_time_only else ALL
    expected = {(case["name"], k, m) for case in cases for m in methods
                for k in ([""] if "original_only" in case else ["", *map(str, coefficients)])}
    if expected != rows.keys():
        raise ValueError(f"missing or unexpected rows: {len(expected ^ rows.keys())}")
    records = {(r["case"], r["coefficient"]): r["queries"] for r in equivalence}
    if len(records) != len(equivalence):
        raise ValueError("duplicate equivalence record")
    certificates = Counter()
    counts = Counter()
    for case in cases:
        name = case["name"]
        statuses = set()
        for k, loop in inputs(case, coefficients):
            counts["inputs"] += 1
            if k is not None:
                fields = FORMULAS + (("exit_condition",) if loop.explicit_exit is not None else ())
                if records.pop((name, k), None) != dict.fromkeys(fields, "unsat"):
                    raise ValueError(f"incorrect equivalence record {name}, {k}")
                counts["equivalence_queries"] += len(fields)
            for method in methods:
                key = (name, str(k) if k is not None else "", method)
                row = rows[key]
                supplemental = method == SENSITIVITY
                counts["extra_runs" if supplemental else "runs"] += 1
                status = row["status"]
                statuses.add(status)
                elapsed = float(row["elapsed_ms"])
                if (status not in {"PROVED", "VIOLATED", "UNKNOWN", "ERROR"}
                        or not math.isfinite(elapsed) or elapsed < 0 or row["expected"] != case["expected"]):
                    raise ValueError(f"invalid row {key}")
                if method in ("ice-dt", SENSITIVITY) and (
                        int(row["rounds"]) < 1 or (not supplemental and int(row["rounds"]) > MAX_ROUNDS)
                        or (supplemental and "round budget" in row["reason"])):
                    raise ValueError(f"invalid rounds {key}")
                if status != "PROVED" or method == "spacer":
                    continue
                try:
                    invariant = (golem.read_model(loop, row["invariant"]) if method == "golem"
                                 else row["invariant"])
                    checks = verify_proof(loop, invariant)
                except Exception as exc:
                    raise ValueError(f"failed certificate {key}") from exc
                if supplemental:
                    counts["extra_proofs"] += 1
                    counts["extra_proof_queries"] += len(checks)
                else:
                    certificates[method] += 1
                    counts["proof_queries"] += len(checks)
        if {"PROVED", "VIOLATED"} <= statuses:
            raise ValueError(f"conflicting results for {name}")
    if records:
        raise ValueError("unexpected equivalence records")
    return dict(counts, certificates=dict(certificates), proofs=sum(certificates.values()))


def sensitivity(rows: dict, originals: set, variants: set) -> list[str]:
    lines = ["", "## ICE-DT 轮数限制的影响", "",
             "补充实验单独重跑，保留每项 10 秒预算，取消 128 轮上限。新增和丢失均相对主实验。", "",
             "| 输入 | 主实验获证 | 仅限时获证 | 新增 | 丢失 | 超过 128 轮 | 仅限时累计秒 |",
             "| --- | ---: | ---: | ---: | ---: | ---: | ---: |"]
    for label, group in (("全部", originals | variants), ("原版", originals), ("改写", variants)):
        before = {i for i in group if rows[(*i, "ice-dt")]["status"] == "PROVED"}
        after = {i for i in group if rows[(*i, SENSITIVITY)]["status"] == "PROVED"}
        extra = [rows[(*i, SENSITIVITY)] for i in group]
        lines.append(f"| {label} | {len(before)} | {len(after)} | {len(after-before)} | "
                     f"{len(before-after)} | {sum(int(r['rounds']) > MAX_ROUNDS for r in extra)} | "
                     f"{sum(float(r['elapsed_ms']) for r in extra)/1000:.2f} |")
    return lines


def summarize(rows: dict, workers: int) -> str:
    keys = {(n, k) for n, k, _ in rows}
    originals = {i for i in keys if not i[1]}
    variants = keys - originals
    proved = {m: {(n, k) for (n, k, method), r in rows.items()
                  if method == m and r["status"] == "PROVED"} for m in ALL}
    lines = [
        f"# B2.2 {LAM4INV_DEV} 同预算对照", "",
        f"{len(originals)} 个原版、{len(variants)} 个等价改写。每项每方法限时 {TIMEOUT_MS} ms，"
        f"ICE 至多 {MAX_ROUNDS} 轮，最多并行 {workers} 个原版组。每次运行独立计时。",
        "所有输入均计入分母。保留率只统计本方法已证明原版的可用改写。"
        "超时包含在未定内，工具错误单列。P90 取上取整秩，计时覆盖全部状态。", "",
        "| 方法 | 原版 | 改写 | 换元保留 | 获证 | 违反 | 未定 | 超时 | 工具错误 | 中位 ms | P90 ms | 累计秒 |",
        "| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    for method in ALL:
        rs = [rows[n, k, method] for n, k in keys]
        p = proved[method]
        retained = {i for i in variants if (i[0], "") in p}
        times = sorted(float(r["elapsed_ms"]) for r in rs)
        counts = Counter(r["status"] for r in rs)
        timeouts = sum(Run(r["case"], r["expected"], None, method, r["status"], r["reason"],
                           float(r["elapsed_ms"])).timed_out for r in rs)
        lines.append(f"| {LABEL.get(method, method)} | {rate(len(p & originals), len(originals))} | "
                     f"{rate(len(p & variants), len(variants))} | {rate(len(p & retained), len(retained))} | "
                     f"{len(p)} | {counts['VIOLATED']} | {counts['UNKNOWN']} | {timeouts} | "
                     f"{counts['ERROR']} | {median(times):.1f} | {times[(9*len(times)-1)//10]:.1f} | "
                     f"{sum(times)/1000:.2f} |")
    lines.extend(["", "## 按原版编号和换元系数配对", "",
                  "| A | B | 输入 | 均获证 | 仅 A | 仅 B | 均未获证 |",
                  "| --- | --- | --- | ---: | ---: | ---: | ---: |"])
    for a, b in (("adaptive-linear", "golem"), ("adaptive-linear", "ice-dt"),
                 ("adaptive-linear", "spacer"), ("golem", "spacer"), ("golem", "ice-dt")):
        for title, group in (("全部", keys), ("原版", originals), ("改写", variants)):
            x, y = proved[a] & group, proved[b] & group
            lines.append(f"| {LABEL.get(a, a)} | {LABEL.get(b, b)} | {title} | {len(x & y)} | "
                         f"{len(x-y)} | {len(y-x)} | {len(group-x-y)} |")
    if any(m == SENSITIVITY for _, _, m in rows):
        lines.extend(sensitivity(rows, originals, variants))
    lines.extend(["", "## 原版与改写逐项结果", "",
                  "每格为原版判定和改写获证数。单变量原版没有改写。", "",
                  "| 编号 | " + " | ".join(LABEL.get(m, m) for m in ALL) + " |",
                  "| --- | " + " | ".join("---:" for _ in ALL) + " |"])
    for name, _ in sorted(originals):
        group = {i for i in variants if i[0] == name}
        cells = [rows[name, "", m]["status"] + (f" · {len(group & proved[m])}/{len(group)}" if group else "")
                 for m in ALL]
        lines.append(f"| {name} | " + " | ".join(cells) + " |")
    return "\n".join(lines) + "\n"


def report(results: Path, output: Path, with_time_only: bool = False) -> None:
    rows, config = load(results, with_time_only)
    equiv = json.loads((results / "existing/equivalence.json").read_text(encoding="utf-8"))
    audit = check_rows(rows, equiv, with_time_only)
    dump(output / "audit.json", {**config, **audit})
    (output / "comparison.md").write_text(summarize(rows, config["workers"]), encoding="utf-8")
    print(audit, flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--results", type=Path, default=OUTPUT)
    parser.add_argument("--output-dir", type=Path, default=OUTPUT)
    parser.add_argument("--with-time-only", action="store_true", help="include the uncapped ICE-DT run")
    args = parser.parse_args()
    report(args.results, args.output_dir, args.with_time_only)
