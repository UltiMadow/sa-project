"""Audit M4.1 certificates, replay budget decisions and compare matched inputs."""

from __future__ import annotations

import argparse
import csv
import json
import math
from collections import Counter
from pathlib import Path
from statistics import median

from .challenge import verify_proof
from .m41 import MANIFESTS, MAX_ROUNDS, OUTPUT, TIMEOUT_MS, development_inputs, digest, settings
from .model import parse_loop
from .stages import MIN_FEEDBACK, PROFILES
from .suites import dump, suite_label


def validate_row(row: dict, final_ms: int = PROFILES["staged"][-1]) -> None:
    profile, stop = row["profile"], row["stop"]
    proved = row["status"] == "PROVED"
    if (row["status"] not in ("PROVED", "UNKNOWN") or proved != bool(row["invariant"])
            or (proved and (stop or row["expected"] == "invalid"))
            or not 0 <= int(row["rounds"]) <= MAX_ROUNDS):
        raise ValueError("inconsistent proof status")
    for field in ("elapsed_ms", "linear_ms", "selection_ms"):
        value = float(row[field])
        if not math.isfinite(value) or value < 0:
            raise ValueError("invalid timing")
    decisions = json.loads(row["decisions"])
    if profile == "full":
        if decisions or stop or row["feedback"] or row["inductive"]:
            raise ValueError("unexpected schedule for M3.3")
        return
    if not 0 <= int(row["inductive"]) <= int(row["feedback"]) <= int(row["linear_rounds"]):
        raise ValueError("invalid linear feedback")
    gates = PROFILES[profile][:-1]
    if len(decisions) > len(gates):
        raise ValueError("too many checkpoints")
    denied = ""
    for index, event in enumerate(decisions):
        required = index + int(event["feedback"] >= MIN_FEEDBACK)
        extend = event["inductive"] >= required
        if (denied or event["checkpoint_ms"] != gates[index] or event["elapsed_ms"] < gates[index]
                or event["required"] != required or event["extend"] is not extend
                or not 0 <= event["inductive"] <= event["feedback"] <= int(row["feedback"])):
            raise ValueError("invalid schedule decision")
        if not extend:
            denied = f"gate-{index+1}"
    if (denied or stop.startswith("gate-")) and stop != denied:
        raise ValueError("checkpoint disagrees with stop reason")
    if stop not in ("", "linear-limit", "global-limit", "gate-1", "gate-2"):
        raise ValueError("unexpected stop reason")
    cap = final_ms if profile == "staged" else PROFILES["fixed"][0]
    if stop == "linear-limit" and float(row["linear_ms"]) < cap:
        raise ValueError("linear limit was not reached")
    if stop == "global-limit" and float(row["elapsed_ms"]) < TIMEOUT_MS:
        raise ValueError("global limit was not reached")


def audit(results: Path) -> tuple[dict, dict]:
    config = json.loads((results / "config.json").read_text(encoding="utf-8"))
    final_ms = config["profiles"]["staged"][-1]

    def validate(loop, row, counts):
        validate_row(row, final_ms)

    return audit_profiles(results, config, settings(final_ms), validate, final_ms=final_ms)


def audit_profiles(results: Path, config: dict, expected: dict, validate, *,
                   selected=None, inputs=None, **metadata) -> tuple[dict, dict]:
    path = results / "results.csv"
    if (any(config[k] != v for k, v in expected.items()) or config["workers"] < 1
            or config["csv_sha256"] != digest(path)):
        raise ValueError("configuration or data mismatch")
    with path.open(encoding="utf-8", newline="") as file:
        raw = list(csv.DictReader(file))
    rows = {(r["split"], r["case"], r["coefficient"], r["profile"]): r for r in raw}
    if len(rows) != len(raw):
        raise ValueError("duplicate rows")
    paired = {}
    counts, proofs = Counter(), Counter()
    for item in development_inputs() if inputs is None else inputs:
        key = item.split, item.name, item.coefficient
        if selected is not None and key not in selected:
            continue
        loop = parse_loop(item.spec)
        counts["inputs"] += 1
        counts["equivalence_queries"] += item.equivalence_checks
        paired[key] = {}
        for profile in expected["profiles"]:
            row = rows.pop((*key, profile), None)
            if not row or row["expected"] != item.expected:
                raise ValueError(f"missing or mislabeled result for {key}, {profile}")
            validate(loop, row, counts)
            counts["runs"] += 1
            if row["status"] == "PROVED":
                counts["proof_queries"] += len(verify_proof(loop, row["invariant"]))
                proofs[profile] += 1
            paired[key][profile] = row
    if rows:
        raise ValueError("unexpected inputs")
    if selected is not None and set(paired) != selected:
        raise ValueError("unexpected selection")
    return paired, dict(counts, proofs=dict(proofs), workers=config["workers"],
                        **metadata, csv_sha256=config["csv_sha256"])


def total(group: list, field: str = "elapsed_ms") -> float:
    return sum(float(r[field]) for r in group) / 1000


def summarize(paired: dict, workers: int, final_ms: int = PROFILES["staged"][-1]) -> str:
    lines = [
        "# M4.1 逐输入配对评测", "",
        f"每个输入每种策略独立启动一个进程，最多 {workers} 个进程并行。"
        "预算为 10 秒、128 轮，线性阶段从短路径检查前开始计时。"
        f"staged 的两个检查点为 1 秒、3 秒，线性上限为 {final_ms} 毫秒，受全局剩余时间约束。"
        "每行耗时包含获证及未定输入，累计秒数为求解时间之和。", "",
        "| 数据集 | 策略 | 原版获证 | 改写获证 | 合计 | 总秒数 | 线性秒数 | 中位 ms | P90 ms | 查询数 |",
        "| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    deltas, decisions, changed = [], [], []
    for split in (*MANIFESTS, "全部"):
        group = {k: g for k, g in paired.items() if split == "全部" or k[0] == split}
        if not group:
            continue
        proved = {}
        for profile in PROFILES:
            rows = [g[profile] for g in group.values()]
            p = {k for k, g in group.items() if g[profile]["status"] == "PROVED"}
            proved[profile] = p
            no = sum(not k[2] for k in group)
            po = sum(not k[2] for k in p)
            times = sorted(float(r["elapsed_ms"]) for r in rows)
            lines.append(f"| {suite_label(split)} | {profile} | {po}/{no} | {len(p)-po}/{len(rows)-no} | "
                         f"{len(p)}/{len(rows)} | {total(rows):.2f} | {total(rows,'linear_ms'):.2f} | "
                         f"{median(times):.1f} | {times[(9*len(times)-1)//10]:.1f} | "
                         f"{sum(int(r['queries']) for r in rows)} |")
            if profile == "staged":
                stops = Counter(r["stop"] for r in rows)
                entered = sum(int(r["linear_queries"]) > 0 for r in rows)
                reached = Counter(e["checkpoint_ms"] for r in rows for e in json.loads(r["decisions"]))
                a, b, _ = PROFILES[profile]
                decisions.append(f"| {suite_label(split)} | {entered} | {reached[a]} | {stops['gate-1']} | "
                                 f"{reached[b]} | {stops['gate-2']} | {stops['linear-limit']} | "
                                 f"{stops['global-limit']} |")
        for source, target in (("full", "fixed"), ("full", "staged"), ("fixed", "staged")):
            before = total([g[source] for g in group.values()])
            after = total([g[target] for g in group.values()])
            gain, loss = proved[target] - proved[source], proved[source] - proved[target]
            fraction = f"{(before-after)/before:.1%}" if before else "—"
            deltas.append(f"| {suite_label(split)} | {source} → {target} | {len(gain)} | {len(loss)} | "
                          f"{before-after:+.2f} | {fraction} |")
    for (split, name, k), group in paired.items():
        if len({r["status"] for r in group.values()}) == 1:
            continue
        cells = [f"{r['stop'] or r['status']} · {float(r['linear_ms']):.0f}" for r in group.values()]
        changed.append(f"| {suite_label(split)} | {name} | {k or '原版'} | " + " | ".join(cells) + " |")
    return "\n".join([
        *lines, "", "## 证明变化与时间节省", "",
        "| 数据集 | 对照方向 | 新增 | 丢失 | 节省秒数 | 节省比例 |",
        "| --- | --- | ---: | ---: | ---: | ---: |", *deltas, "",
        "## staged 的决策记录", "",
        "| 数据集 | 启动线性查询 | 到达 1 秒检查 | 首次停机 | 到达 3 秒检查 | 二次停机 | 线性上限 | 总时限 |",
        "| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |", *decisions, "",
        "## 至少两种策略判定不同的输入", "",
        "单元格为判定或停机原因及线性阶段耗时（毫秒）。", "",
        "| 数据集 | 程序 | 系数 | full | fixed | staged |",
        "| --- | --- | ---: | --- | --- | --- |", *changed, "",
    ])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--results", type=Path, default=OUTPUT)
    parser.add_argument("--output-dir", type=Path, default=OUTPUT)
    args = parser.parse_args()
    data, report = audit(args.results)
    dump(args.output_dir / "audit.json", report)
    table = summarize(data, report["workers"], report["final_ms"])
    (args.output_dir / "comparison.md").write_text(table, encoding="utf-8")
    print(report)
