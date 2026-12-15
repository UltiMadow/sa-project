"""Rebuild named comparison tables from the frozen measurements."""

from __future__ import annotations

import argparse
import csv
import json
from collections import Counter
from math import ceil
from pathlib import Path
from statistics import median

from loopinv import suites
from . import frozen
from .audit import audit
from .catalog import DATASETS, METHODS, ablations


def rate(n, total):
    return f"{n}/{total} ({n/total:.2%})" if total else "—"


def metrics(data, method):
    rows = [g[method] for g in data.values()]
    orig = {k for k in data if k[2] == ""}
    proved = {k for k, g in data.items() if g[method]["status"] == "PROVED"}
    eligible = {k for k in data if k[2] and (*k[:2], "") in proved}
    times = sorted(float(r["elapsed_ms"]) for r in rows)
    statuses = Counter(r["status"] for r in rows)
    safe = sum(g["verdict"] == "safe" for g in data.values())
    return dict(original=rate(len(orig & proved), len(orig)),
                rewrite=rate(len(proved-orig), len(data)-len(orig)),
                retained=rate(len(proved & eligible), len(eligible)),
                extra=len(proved-orig-eligible), proof=rate(len(proved), len(data)),
                coverage=rate(len(proved), safe), unsafe=statuses["VIOLATED"], unknown=statuses["UNKNOWN"],
                errors=statuses["ERROR"], decided=len(proved) + statuses["VIOLATED"],
                seconds=sum(times)/1000, median=median(times), p95=times[ceil(len(times)*.95)-1],
                max_ms=max(times), timeouts=sum(r["status"] == "UNKNOWN" and any(
                    term in r["reason"].lower() for term in ("time budget", "timed out", "timeout", "canceled"))
                    for r in rows))


def table(lines, headers, rows):
    lines += ["| " + " | ".join(headers) + " |", "| --- |" + " ---: |"*(len(headers)-1)]
    lines.extend("| " + " | ".join(map(str, row)) + " |" for row in rows)
    lines.append("")


def groups(data):
    for split in suites.FINAL:
        yield DATASETS[split], {k: v for k, v in data.items() if k[0] == split}
    yield "合计", data


def comparison(data, report, extra=None):
    lines = ["# LoopInv 泛化评测", "",
             f"冻结版本 [`{frozen.COMMIT[:7]}`](https://github.com/UltiMadow/sa-project/commit/{frozen.COMMIT})。"
             f"每项 10 秒，LoopInv 和 ICE-DT 均限 128 轮。每项启动新进程，最多 {report['workers']} 个并行。"
             "原版与改写单独求解。所有安全覆盖率的分母都来自计时后的证明或错误路径核验。", ""]
    for title, group in groups(data):
        lines += [f"## {title}", ""]
        stats = {METHODS[p]: metrics(group, p) for p in frozen.METHODS}
        table(lines, ("方法", "原版获证", "改写获证", "换元保留", "改写新增", "总获证", "安全覆盖率"),
              [(p, v["original"], v["rewrite"], v["retained"], v["extra"], v["proof"], v["coverage"])
               for p, v in stats.items()])
        table(lines, ("方法", "检出错误", "未定", "其中超时", "工具异常", "判定数", "累计秒", "中位 ms", "P95 ms"),
              [(p, v["unsafe"], v["unknown"], v["timeouts"], v["errors"], v["decided"],
                f"{v['seconds']:.3f}", f"{v['median']:.2f}", f"{v['p95']:.2f}") for p, v in stats.items()])
    lines += ["换元保留只统计各方法已证原版对应的改写。改写新增是原版未获证、改写后获证的数量。"
              "判定数合并安全证明和检出的错误。累计秒数含全部未定和超时。", "",
              "## 与 LoopInv 的逐项比较", ""]
    ours = {k for k, g in data.items() if g["M6.3"]["status"] == "PROVED"}
    pairs = []
    for method in frozen.METHODS[1:]:
        theirs = {k for k, g in data.items() if g[method]["status"] == "PROVED"}
        pairs.append((METHODS[method], len(ours & theirs), len(ours-theirs), len(theirs-ours)))
    table(lines, ("对照", "共同证明", "仅 LoopInv 证明", "仅对照证明"), pairs)
    shared = {k: g for k, g in data.items()
              if all(g[p]["status"] == "PROVED" for p in frozen.METHODS)}
    if shared:
        lines += [f"四种方法共同证明的 {len(shared)} 个输入单独比较如下。", ""]
        costs = []
        for method in frozen.METHODS:
            v = metrics(shared, method)
            costs.append((METHODS[method], f"{v['seconds']:.3f}", f"{v['median']:.2f}", f"{v['p95']:.2f}"))
        table(lines, ("方法", "累计秒", "中位 ms", "P95 ms"), costs)
    dup = report["overlap"]["within_test"]
    reduced = {k:g for k,g in data.items() if k[1] not in dup}
    lines += ["## 重复程序敏感性", "",
              "按入口、非停顿转移和错误退出三个关系检查变量重命名等价性。"
              f"与开发集匹配 {len(report['overlap']['development_matches'])} 对。"
              f"留出集内部发现 {len(dup)} 个重复原版。主表保留原始清单。"
              "下表仅保留每组首个原版和它的全部改写，结果为主实验子集。", ""]
    table(lines, ("方法", "原版获证", "改写获证", "总获证", "安全覆盖率"),
          [(METHODS[p], s["original"], s["rewrite"], s["proof"], s["coverage"])
           for p in frozen.METHODS for s in [metrics(reduced, p)]])
    if extra:
        lines += ["## ICE-DT 仅限时复测", "",
                  "取消轮数上限后重新运行全部输入，仍限 10 秒。单独报告，不替换主实验结果。", ""]
        rows = []
        for title, group in groups(data):
            new = {k: dict(extra[k], verdict=g["verdict"]) for k, g in group.items()}
            old_proved = {k for k,g in group.items() if g["ice-dt"]["status"] == "PROVED"}
            now_proved = {k for k,g in new.items() if g["ice-dt"]["status"] == "PROVED"}
            v = metrics(new, "ice-dt")
            rows.append((title, len(old_proved), v["proof"], len(now_proved-old_proved),
                         len(old_proved-now_proved), v["timeouts"], f"{v['seconds']:.3f}"))
        table(lines, ("数据集", "128 轮获证", "仅限时获证", "新增", "丢失", "超时", "累计秒"), rows)
    lines += ["## 逐程序结果", "",
              "每格按原版、−3、−1、+1、+3 的顺序记录。✓ 表示获证，× 表示检出错误，? 表示未定，! 表示工具异常。", ""]
    marks = {"PROVED": "✓", "VIOLATED": "×", "UNKNOWN": "?", "ERROR": "!"}
    for title, group in list(groups(data))[:-1]:
        lines += [f"### {title}", ""]
        rows = []
        for split, case, k in group:
            if not k:
                cells = [" ".join(marks[group[split, case, c][p]["status"]]
                                  for c in ("", *map(str, suites.COEFFICIENTS))) for p in frozen.METHODS]
                rows.append((case, *cells))
        table(lines, ("程序", *(METHODS[p] for p in frozen.METHODS)), rows)
    return "\n".join(lines)


def save_named(path, data, extra):
    with path.open("w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f, lineterminator="\n")
        writer.writerow(["dataset", "case", "coefficient", "method", "protocol", "status",
                         "reference", "elapsed_ms", "rounds", "queries", "reason"])
        for (split, case, k), g in data.items():
            pairs = [(METHODS[p], "main", g[p]) for p in frozen.METHODS]
            if extra:
                pairs.append(("ICE-DT", "time-only", extra[split, case, k]["ice-dt"]))
            for name, run, r in pairs:
                writer.writerow([DATASETS[split], case, k, name, run, r["status"], g["verdict"],
                                 r["elapsed_ms"], r["rounds"], r["queries"], r["reason"]])


def rebuild(root, out, time_only):
    data, report = audit(root)
    extra = None
    if time_only:
        extra, supplement = audit(root / "ice-dt-time-only", True, data)
        if any(report[k] != supplement[k] for k in ("python", "z3", "workers", "timeout_ms")):
            raise ValueError("supplemental environment mismatch")
        report["ice_dt_time_only"] = supplement
    text, profiles = ablations()
    out.mkdir(parents=True, exist_ok=True)
    suites.dump(out / "audit.json", report)
    suites.dump(out / "variants.json", profiles)
    (out / "ABLATION.md").write_text(text, encoding="utf-8")
    (out / "comparison.md").write_text(comparison(data, report, extra), encoding="utf-8")
    save_named(out / "decisions.csv", data, extra)
    print(json.dumps(report["outcomes"], ensure_ascii=False))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--results", type=Path, default=frozen.OUTPUT)
    parser.add_argument("--output-dir", type=Path, default=frozen.OUTPUT)
    parser.add_argument("--include-time-only", action="store_true")
    args = parser.parse_args()
    rebuild(args.results, args.output_dir, args.include_time_only)
