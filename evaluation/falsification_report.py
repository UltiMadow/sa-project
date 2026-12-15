"""Independently replay all recorded evidence and tabulate paired development results."""

from __future__ import annotations

import argparse
import csv
import json
import math
from collections import Counter
from pathlib import Path
from statistics import median

from loopinv import m41
from loopinv.challenge import verify_proof
from loopinv.model import parse_loop
from loopinv.suites import dump
from loopinv.trace import check_trace
from loopinv.verify import BASE, BMC, RECOVER
from . import falsification as experiment
from . import synthetic
from .catalog import DATASETS

HERE = Path(__file__).resolve().parents[1] / "benchmarks"
LABELS = dict(shallow="浅层错误", deep="深层错误", branching="分支错误", arithmetic="算术错误",
              unreachable="不可达错误状态")


def key(row):
    return row["split"], row["case"], row["coefficient"]


def reference(suite):
    if suite == "dev":
        return synthetic.load_cases("dev", references=True)
    audit = json.loads((HERE / "m63/dev/audit.json").read_text(encoding="utf-8"))
    return {key(row) for row in audit["errors"]}


def validate(loop, row, unsafe, minimum):
    status, method = row["status"], row["profile"]
    proof, raw = row["invariant"], row["trace"]
    depth = None
    if status == "PROVED" and not unsafe and proof and not raw and method != BMC:
        verify_proof(loop, proof)
    elif status == "VIOLATED" and unsafe and raw and not proof and method != BASE:
        trace = json.loads(raw)
        check_trace(loop, trace)
        depth = trace["depth"]
        if method == BMC:
            if (trace["source"] != "bmc" or depth != minimum or int(row["last_unsat"]) != depth-1
                    or int(row["queries"]) != depth+1 or depth > experiment.DEPTH):
                raise ValueError("unverified shortest-path claim")
        elif trace["source"] not in ("ice-graph", "short-trace"):
            raise ValueError("incorrect trace source")
    elif status == "UNKNOWN" and not proof and not raw:
        if method == BMC and row["reason"] == "depth bound exhausted" and (
                int(row["last_unsat"]) != experiment.DEPTH or int(row["queries"]) != experiment.DEPTH+1):
            raise ValueError("incomplete bounded search")
    else:
        raise ValueError(f"missing or contradictory evidence: {key(row)} {method} {status}")
    return depth


def audit(suite, folder):
    config = json.loads((folder / "config.json").read_text(encoding="utf-8"))
    profiles = [BASE, RECOVER] + ([BMC] if suite == "dev" else [])
    expected = json.loads(json.dumps(experiment.profiles_for(suite)))
    if (config["suite"] != suite or config["csv_sha256"] != m41.digest(folder / "results.csv")
            or list(config["profiles"]) != profiles or config["timeout_ms"] != experiment.TIMEOUT
            or config["profiles"] != expected):
        raise ValueError("changed results or configuration")
    with (folder / "results.csv").open(encoding="utf-8") as stream:
        raw = list(csv.DictReader(stream))
    rows = {(key(r), r["profile"]): r for r in raw}
    items = list(experiment.inputs(suite))
    if (len(rows) != len(raw) or len(rows) != len(items)*len(profiles)
            or sum(i.equivalence_checks for i in items) != config["equivalence_queries"]):
        raise ValueError("incomplete or repeated input")
    refs = reference(suite)
    pairs = []
    for item in items:
        name = item.split, item.name, item.coefficient
        loop = parse_loop(item.spec)
        minimum = None
        if suite == "dev":
            label = LABELS[item.split]
            ref = refs[item.name]
            synthetic.check_reference(item.spec, ref)
            unsafe = "trace" in ref
            if unsafe:
                minimum = ref["trace"]["depth"]
        else:
            label = DATASETS[item.split] if item.split in m41.MANIFESTS else DATASETS["modular"]
            unsafe = name in refs if item.split in m41.MANIFESTS else item.expected == "invalid"
        pair = dict(label=label, unsafe=unsafe)
        for method in profiles:
            row = rows.pop((name, method))
            row["depth"] = validate(loop, row, unsafe, minimum)
            pair[method] = row
        pairs.append(pair)
    if sum(p["unsafe"] for p in pairs) != (38 if suite == "dev" else 46):
        raise ValueError("reference coverage mismatch")
    return pairs, profiles, config


def metrics(pairs, method):
    rows = [p[method] for p in pairs]
    times = sorted(float(r["elapsed_ms"]) for r in rows)
    replay = sum(float(r["replay_ms"]) for r in rows)
    traces = [json.loads(r["trace"]) for r in rows if r["trace"]]
    statuses = Counter(r["status"] for r in rows)
    return dict(inputs=len(rows), proved=statuses["PROVED"], violated=len(traces),
                unknown=statuses["UNKNOWN"], queries=sum(int(r["queries"]) for r in rows),
                seconds=round(sum(times)/1000, 4), median_ms=round(median(times), 3),
                p95_ms=times[math.ceil(.95*len(times))-1], replay_ms=round(replay, 3),
                sources=dict(Counter(t["source"] for t in traces)),
                depth_histogram=dict(sorted(Counter(t["depth"] for t in traces).items())),
                unknown_reasons=dict(Counter(r["reason"] for r in rows if r["status"] == "UNKNOWN")))


def report(root, out):
    lines = ["# LoopInv 证伪开发评测", "",
             "冻结版 LoopInv 取自提交 `154acbc`。每输入每方法限时 10 秒，ICE 最多 128 轮，"
             "Incremental BMC 逐层检查深度 0 到 100。每次在独立进程运行，轮换方法顺序。",
             "", "耗时含失败运行与在线证书检查，按输入累加，不含进程启动、输入解析及离线核验。"
             "回放列只统计在线错误证书检查。P95 取向上取整的分位次序。单轮计时会受到并发与调度影响。",
             "", "每条 PROVED 重新解析不变量并用 Z3 验证三项义务。每条 VIOLATED 按原始循环逐步核验。"
             "出现证据缺失、相互矛盾或与标签不符时，脚本终止。", ""]
    for suite in ("regression", "dev"):
        pairs, methods, config = audit(suite, root / suite)
        title = "回归集" if suite == "regression" else "Synthetic-Falsification 开发集"
        unsafe = sum(p["unsafe"] for p in pairs)
        safe = len(pairs) - unsafe
        stats = {m: metrics(pairs, m) for m in methods}
        gained = sum(p[BASE]["status"] != "PROVED" and p[RECOVER]["status"] == "PROVED" for p in pairs)
        lost = sum(p[BASE]["status"] == "PROVED" and p[RECOVER]["status"] != "PROVED" for p in pairs)
        dump(out / suite / "audit.json", dict(inputs=len(pairs), safe=safe, unsafe=unsafe, gained=gained,
                                               lost=lost, methods=stats, csv_sha256=config["csv_sha256"]))
        lines += [f"## {title}", "", f"{safe} 个安全输入，{unsafe} 个错误输入，{config['workers']} 个并行进程。"
                  f"路径恢复相对冻结版新增安全证明 {gained} 个，丢失 {lost} 个。", "",
                  "| 方法 | 安全证明 | 错误检出 | 未定 | 判定率 | 查询数 | 累计秒 | 中位毫秒 | P95 毫秒 | 回放毫秒 |",
                  "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|"]
        for method, m in stats.items():
            rate = (m["proved"] + m["violated"]) / len(pairs)
            lines.append(f"| {method} | {m['proved']}/{safe} | {m['violated']}/{unsafe} | {m['unknown']} | "
                         f"{rate:.2%} | {m['queries']} | {m['seconds']:.2f} | {m['median_ms']:.2f} | "
                         f"{m['p95_ms']:.2f} | {m['replay_ms']:.2f} |")
        lines += ["", "各组按“安全证明数 / 错误检出数 / 未定数”列出。", "",
                  "| 分组 | 安全 | 错误 | " + " | ".join(methods) + " |", "|---|---:|---:|" + "---:|"*len(methods)]
        groups = list(LABELS.values()) if suite == "dev" else list(dict.fromkeys(p["label"] for p in pairs))
        for group in groups:
            subset = [p for p in pairs if p["label"] == group]
            bugs = sum(p["unsafe"] for p in subset)
            counts = [metrics(subset, m) for m in methods]
            lines.append(f"| {group} | {len(subset)-bugs} | {bugs} | " +
                         " | ".join(f"{s['proved']} / {s['violated']} / {s['unknown']}" for s in counts) + " |")
        sources = stats[RECOVER]["sources"]
        lines += ["", f"路径恢复从 ICE 图取得 {sources.get('ice-graph', 0)} 条证书，"
                  f"从已有的短路径查询取得 {sources.get('short-trace', 0)} 条。"
                  f"[逐例结果]({suite}/results.csv) · [深度分布和停止原因]({suite}/audit.json) · "
                  f"[运行配置]({suite}/config.json)", ""]
    if (root / "serial/dev").is_dir():
        serial, _, serial_config = audit("dev", root / "serial/dev")
        if serial_config["workers"] != 1 or serial_config["source_sha256"] != config["source_sha256"]:
            raise ValueError("serial run must reuse the same package with one worker")
        lines += ["## 专项开发集单进程复测", "",
                  "同一组输入按相同顺序重跑。判定变化按程序逐个比较，耗时包含未定输入。", "",
                  "| 方法 | 安全证明 | 错误检出 | 未定 | 判定变化 | 累计秒 | 中位毫秒 | P95 毫秒 |",
                  "|---|---:|---:|---:|---:|---:|---:|---:|"]
        repeated = {}
        for method in methods:
            m = metrics(serial, method)
            changed = [a[method]["case"] for a, b in zip(pairs, serial, strict=True)
                       if a[method]["status"] != b[method]["status"]]
            repeated[method] = dict(m, changed=changed)
            lines.append(f"| {method} | {m['proved']} | {m['violated']} | {m['unknown']} | "
                         f"{len(changed)} | {m['seconds']:.2f} | {m['median_ms']:.2f} | {m['p95_ms']:.2f} |")
        dump(out / "serial/dev/audit.json", dict(methods=repeated, csv_sha256=serial_config["csv_sha256"]))
        lines += ["", "[单进程逐例结果](serial/dev/results.csv) · [核验记录](serial/dev/audit.json)", ""]
    lines += ["## 评测边界", "",
              "回归集含 LoopInv 开发集的 172 个原版、656 个改写及 Synthetic-Modular 的 30 个原版。"
              "已知错误取自[开发集证据](../m63/dev/audit.json)及[同余专项标签](../m5/synthetic-modular.json)。",
              "", "新专项的[程序与参考答案](../synthetic-falsification/manifest.json)分开保存。"
              "用独立的非增量公式排除所有更短路径，并对安全对照验证参考不变量和错误出口的可满足性。"
              "只对 45 个开发原版运行算法，另外 25 个留出原版只做数据核验。"
              "ICE 图的最短路径仅限已观察到的边。BMC 排除所有更浅深度后才能报告全局最短路径。"
              "达到深度上限仍然返回 UNKNOWN。", ""]
    (out / "RESULTS.md").write_text("\n".join(lines), encoding="utf-8")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--results", type=Path, default=experiment.OUTPUT)
    parser.add_argument("--output-dir", type=Path)
    args = parser.parse_args()
    report(args.results, args.output_dir or args.results)
