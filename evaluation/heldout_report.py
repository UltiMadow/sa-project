"""Replay held-out evidence and rebuild the comparison independently of live solvers."""

import argparse
import csv
import json
import math
from collections import Counter
from pathlib import Path
from statistics import median

from loopinv import m41, suites
from . import audit, heldout as run, quadratic_report, reachability, scheduling, scheduling_report, synthetic
from .catalog import DATASETS
from .heldout import METHODS, NEW, REPEAT

NAMES = {"quadratic": "LoopInv", "spacer": "Z3 Spacer", "golem": "Golem", "ice-dt": "ICE-DT"}
TITLES = {"aeval": "AE-VAL Multi-Phase / Unsafe", "synthetic": "Synthetic-Falsification",
          **{s: DATASETS[s] for s in REPEAT}}
REFERENCE_SHA = "e571aa34691f9361ce106b27ecf8ae07baa8745af40c7fda0d2470b1d5d188fa"
DECISIONS = ("PROVED", "VIOLATED")


def references(cases):
    """Use the pre-existing labels only after the timed experiment."""
    path = run.ROOT / "benchmarks/generalization/audit.json"
    if m41.digest(path) != REFERENCE_SHA:
        raise ValueError("changed Code2Inv reference")
    old = json.loads(path.read_text(encoding="utf-8"))
    code = {(r["dataset"], r["case"], r["coefficient"]): {"safe": "PROVED", "unsafe": "VIOLATED"}[r["verdict"]]
            for r in old["reference"]}
    ae = reachability.load("aeval", "references.json")
    syn = synthetic.load_cases("test", references=True)
    expected = {}
    for c in cases:
        key = scheduling_report.key(c)
        suite, name, coef = key
        if suite == "synthetic":
            ref = syn.pop(name)
            synthetic.check_reference(c["spec"], ref)
            expected[key] = "VIOLATED" if "trace" in ref else "PROVED"
        elif suite == "aeval":
            expected[key] = ae[name]
        else:
            expected[key] = code.pop((TITLES[suite], name, coef))
    counts = Counter(k[0] for k, v in expected.items() if v == "PROVED")
    if syn or code or counts != {"aeval": 18, "synthetic": 3, "extended-test": 40, "holdout": 165}:
        raise ValueError("inconsistent reference coverage")
    return expected


def validate(loop, row, expected, counts, *, time_only=False):
    method, status = row["method"], row["status"]
    if status not in (expected, "UNKNOWN", "ERROR"):
        raise ValueError("contradiction with reference")
    if method != "quadratic":
        if row["trace"]:
            raise ValueError("unexpected baseline trace")
        audit.validate(loop, dict(row, profile=method, expected="unclassified"), counts, time_only)
        return
    extra = json.loads(row["details"])
    if not isinstance(extra, dict) or set(extra) & set(row):
        raise ValueError("invalid solver diagnostics")
    # The scheduling and guide auditors consume CSV fields, including nested JSON.
    converted = dict.fromkeys(scheduling.FIELDS + scheduling.GUIDES, "")
    converted.update(row)
    for k, v in extra.items():
        if v is not None:
            converted[k] = json.dumps(v) if isinstance(v, (list, dict)) else str(v)
    scheduling_report.validate(loop, converted, expected)
    quadratic_report.check_attempt(converted)
    if status == "PROVED":
        counts["LoopInv_certificates"] += 1
    if status == "VIOLATED":
        counts["LoopInv_traces"] += 1


def load_time_only(root, config, cases, expected):
    from . import heldout_ice
    table = root / "ice-time.csv"
    protocol = json.loads((root / "ice-time.json").read_text(encoding="utf-8"))
    common = ("commit", "source_sha256", "inputs_sha256", "timeout_ms", "python", "z3")
    if (any(config[k] != protocol[k] for k in common)
            or protocol["profile"] != dict(config["profiles"]["ice-dt"], max_rounds=None)
            or protocol["runner_sha256"] != m41.digest(Path(heldout_ice.__file__))
            or protocol["csv_sha256"] != m41.digest(table)):
        raise ValueError("different ICE-DT sensitivity experiment")
    with table.open(encoding="utf-8", newline="") as stream:
        raw = list(csv.DictReader(stream))
    rows = {(r["suite"], r["case"], r["coefficient"]): r for r in raw}
    if len(raw) != len(rows) or set(rows) != expected.keys():
        raise ValueError("missing or duplicate ICE-DT measurements")
    counts = Counter()
    for case in cases:
        key = scheduling_report.key(case)
        r = rows[key]
        if r["method"] != "ice-dt":
            raise ValueError("wrong sensitivity method")
        validate(reachability.parse(case["spec"]), r, expected[key], counts, time_only=True)
    return rows, dict(runs=len(raw), csv_sha256=protocol["csv_sha256"], evidence=dict(counts))


def time_summary(groups):
    runs = [g["ice-time"] for g in groups]
    original = {i for i, g in enumerate(groups) if g["ice-dt"]["status"] == "PROVED"}
    unlimited = {i for i, r in enumerate(runs) if r["status"] == "PROVED"}
    return dict(safe=sum(g["expected"] == "PROVED" for g in groups),
                capped=len(original), time_only=len(unlimited), gained=len(unlimited-original),
                lost=len(original-unlimited), timeouts=sum(map(timeout, runs)),
                seconds=round(sum(float(r["elapsed_ms"]) for r in runs)/1000, 6))


def sensitivity_table(data):
    lines = ["## ICE-DT 轮数上限的影响", "",
             "单独取消 128 轮限制，保留每项 10 秒。仅统计安全证明，耗时和超时覆盖所有输入。"
             "这组复测不计入主实验。[原始结果](ice-time.csv) · [配置](ice-time.json)", "",
             "| 输入 | 限轮获证 | 仅限时获证 | 新增 | 丢失 | 仅限时超时 | 仅限时累计秒 |",
             "| --- | ---: | ---: | ---: | ---: | ---: | ---: |"]
    for key, label in (("new", "首次留出"), ("retest", "历史复测")):
        t = data[key]
        lines.append(f"| {label} | {t['capped']}/{t['safe']} | {t['time_only']}/{t['safe']} | "
                     f"{t['gained']} | {t['lost']} | {t['timeouts']} | {t['seconds']:.3f} |")
    return lines + [""]


def load(root, include_time_only=False):
    config = json.loads((root / "config.json").read_text(encoding="utf-8"))
    cases, checks = run.inputs()
    params = json.loads(json.dumps(run.settings(cases)))
    eq = root / "equivalence.json"
    table = root / "results.csv"
    if (any(config[k] != v for k, v in params.items())
            or config["runner_sha256"] != m41.digest(Path(run.__file__))
            or config["csv_sha256"] != m41.digest(table) or config["equivalence_sha256"] != m41.digest(eq)
            or json.loads(eq.read_text(encoding="utf-8")) != json.loads(json.dumps(checks))):
        raise ValueError("changed settings, measurements or equivalence checks")
    csv.field_size_limit(64 * 1024**2)
    with table.open(encoding="utf-8", newline="") as f:
        raw = list(csv.DictReader(f))
    rows = {((r["suite"], r["case"], r["coefficient"]), r["method"]): r for r in raw}
    if len(rows) != len(raw) or len(rows) != len(cases)*len(METHODS):
        raise ValueError("missing or duplicate measurement")
    expected = references(cases)
    counts = Counter()
    groups = []
    for c in cases:
        key = scheduling_report.key(c)
        loop = reachability.parse(c["spec"])
        group = dict(suite=c["suite"], case=c["name"], family=c["family"],
                     coefficient=c["coefficient"], expected=expected[key])
        for method in METHODS:
            r = rows.pop((key, method))
            try:
                validate(loop, r, expected[key], counts)
            except ValueError as exc:
                raise ValueError(f"{key} {method}: {exc}") from exc
            group[method] = r
        groups.append(group)
    if rows:
        raise ValueError("unmatched measurement")
    info = dict(commit=run.COMMIT, csv_sha256=config["csv_sha256"], code2inv_reference_sha256=REFERENCE_SHA,
                inputs=len(groups), runs=len(raw), rewrites=len(checks),
                equivalence_queries=sum(len(c["checks"]) for c in checks), evidence=dict(counts))
    if include_time_only:
        sensitivity, metadata = load_time_only(root, config, cases, expected)
        for g in groups:
            g["ice-time"] = sensitivity[g["suite"], g["case"], g["coefficient"]]
        info["ice_time_only"] = metadata
    return groups, info, config


def timeout(r):
    return r["status"] == "UNKNOWN" and (float(r["elapsed_ms"]) >= run.TIMEOUT or any(
        t in r["reason"].lower() for t in ("timeout", "timed out", "time budget", "canceled")))


def metrics(groups, method):
    rows = [g[method] for g in groups]
    counts = Counter(r["status"] for r in rows)
    times = sorted(float(r["elapsed_ms"]) for r in rows)
    common = [g for g in groups if all(g[m]["status"] in DECISIONS for m in METHODS)]
    return dict(inputs=len(groups), safe=sum(g["expected"] == "PROVED" for g in groups),
                proved=counts["PROVED"], violated=counts["VIOLATED"], unknown=counts["UNKNOWN"],
                errors=counts["ERROR"], timeouts=sum(map(timeout, rows)),
                seconds=round(sum(times)/1000, 6), median_ms=median(times), p95_ms=times[math.ceil(.95*len(times))-1],
                common=len(common), common_s=round(sum(float(g[method]["elapsed_ms"]) for g in common)/1000, 6))


def retention(groups, method):
    def proved(g):
        return g[method]["status"] == "PROVED"
    originals = {(g["suite"], g["case"]) for g in groups if not g["coefficient"] and proved(g)}
    variants = [g for g in groups if g["coefficient"]]
    eligible = [g for g in variants if (g["suite"], g["case"]) in originals]
    return dict(original=len(originals), variants=sum(map(proved, variants)),
                retained=sum(map(proved, eligible)), eligible=len(eligible))


def rate(x, n):
    return f"{x}/{n} ({x/n:.1%})" if n else "—"


def comparison(stats):
    lines = ["| 方法 | 证明安全 | 检出错误 | 正确判定 | 未定（含超时） | 其中超时 | 运行错误 | 累计秒 | 中位毫秒 | P95 毫秒 |",
             "| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |"]
    for method, r in stats.items():
        n, p, v, s = r["inputs"], r["proved"], r["violated"], r["safe"]
        lines.append(f"| {NAMES[method]} | {rate(p, s)} | {rate(v, n-s)} | {rate(p+v, n)} | "
                     f"{r['unknown']} | {r['timeouts']} | {r['errors']} | {r['seconds']:.3f} | "
                     f"{r['median_ms']:.2f} | {r['p95_ms']:.2f} |")
    return lines


def write_decisions(out, groups):
    fields = ("suite", "family", "case", "coefficient", "expected")
    with (out / "decisions.csv").open("w", encoding="utf-8", newline="") as stream:
        writer = csv.writer(stream, lineterminator="\n")
        writer.writerow((*fields, *(label for m in METHODS for label in (NAMES[m], NAMES[m]+" ms"))))
        for g in groups:
            writer.writerow([*(g[k] for k in fields), *(value for m in METHODS
                             for value in (g[m]["status"], g[m]["elapsed_ms"]))])


def breakdown(groups, by_family=False):
    def label(g):
        return (g["suite"], g["family"] if by_family else "")
    lines = ["| 数据集或程序族 | 安全 / 错误 | LoopInv | Z3 Spacer | Golem | ICE-DT |",
             "| --- | ---: | ---: | ---: | ---: | ---: |"]
    for suite, family in dict.fromkeys(map(label, groups)):
        subset = [g for g in groups if label(g) == (suite, family)]
        safe = sum(g["expected"] == "PROVED" for g in subset)
        cells = [family or TITLES[suite], f"{safe} / {len(subset)-safe}"]
        for m in METHODS:
            c = Counter(g[m]["status"] for g in subset)
            cells.append(f"{c['PROVED']} / {c['VIOLATED']}")
        lines.append("| " + " | ".join(cells) + " |")
    return lines


def report(root, out, include_time_only=False):
    groups, info, config = load(root, include_time_only)
    out.mkdir(parents=True, exist_ok=True)
    write_decisions(out, groups)
    fresh = [g for g in groups if g["suite"] in NEW]
    repeat = [g for g in groups if g["suite"] in REPEAT]
    sections = {"new": fresh, "retest": repeat, "all": groups}
    sections.update({s: [g for g in groups if g["suite"] == s] for s in TITLES})
    info["results"] = {s: {m: metrics(gs, m) for m in METHODS} for s, gs in sections.items()}
    info["retention"] = {m: retention(repeat, m) for m in METHODS}
    if include_time_only:
        info["ice_time_only"].update(new=time_summary(fresh), retest=time_summary(repeat))
    suites.dump(out / "audit.json", info)
    lines = ["# 冻结版 LoopInv 泛化评测", "",
             "[逐例对照](decisions.csv) · [原始输出与证据](results.csv) · [配置](config.json) · "
             "[审计统计](audit.json) · [换元核验](equivalence.json)", "",
             f"使用 [m8.4-frozen](https://github.com/UltiMadow/sa-project/commit/{run.COMMIT}) "
             f"的求解器及基线，每方法每输入 10 秒，{info['runs']:,} 次独立运行。"
             "首次使用的 61 项与旧版测过的 210 项分开计分。", "",
             "## 首次评测的留出集", "",
             "AE-VAL 按程序族留出 18 对安全与错误程序，Synthetic-Falsification 按模板留出 25 个程序。"
             "分母分别为参考安全数、参考错误数和全部输入数。", "",
             *comparison(info["results"]["new"]), "",
             "下列各列按“证明安全数 / 检出错误数”排列。前四族来自 AE-VAL，后五组来自合成集。", "",
             *breakdown(fresh, True), ""]
    for s in NEW:
        lines.extend([f"### {TITLES[s]}", "", *comparison(info["results"][s]), ""])
    lines.extend(["## Code2Inv 复测", "",
                  "这两份清单已在 [上一轮评测](../generalization/RESULTS.md) 中使用。"
                  "沿用原清单和经核验的参考结论，保留集合内的重复程序，所有方法重新计时。"
                  f"42 个原版各有 4 个改写，共通过 {info['equivalence_queries']} 次等价性检查。", "",
                  *comparison(info["results"]["retest"]), "", *breakdown(repeat), "",
                  "仅当该方法证明原版时，才把它对应的四个改写计入保留率分母。", "",
                  "| 方法 | 原版获证 | 改写获证 | 已证原版的改写保留率 |",
                  "| --- | ---: | ---: | ---: |"])
    for method, r in info["retention"].items():
        lines.append(f"| {NAMES[method]} | {r['original']}/42 | {r['variants']}/168 | "
                     f"{rate(r['retained'], r['eligible'])} |")
    lines.extend(["", "## 全部输入的工作量", "",
                  "此表混合了新留出、历史复测和相关改写，不能作为独立样本的泛化率。", "",
                  *comparison(info["results"]["all"]), "", *breakdown(groups), "",
                  *(sensitivity_table(info["ice_time_only"]) if include_time_only else []),
                  "## 运行与核验", "",
                  f"- Python {config['python']}，Z3 {config['z3']}。每项使用全新进程，轮换方法派发顺序，"
                  f"并发上限 {config['workers']}。累计秒包含未定、超时和清理时间，排除 Python 进程启动、"
                  "输入解析、改写和离线复核。P95 按最近秩计算。",
                  "- LoopInv 使用 `quadratic`，ICE 阶段最多 2 秒、128 轮，与探测及后续证伪共享 10 秒。"
                  "ICE-DT 使用项目内的 ICE-DT-penalty 复现版，最多 128 轮，仅合成安全证明。"
                  "Z3 Spacer 使用 Fixedpoint。Golem 0.10.0 使用 Spacer 引擎，计入编码、启动及内置见证验证。",
                  "- 超过 10 秒的结论不计分。超时按未定且耗尽限时或明确报告超时、取消统计。"
                  "未定包含轮数耗尽。每项只测一次，时间受机器负载影响。",
                  "- 对照 AE-VAL 上游标签、合成集参考证据和既有 Code2Inv 审计结论。"
                  "离线重放 LoopInv 的不变量与错误路径、Golem 模型、ICE-DT 不变量。"
                  "Spacer 仅核对判定，Golem 的错误结论依赖其内置验证。"
                  "离线检查不补分。", ""])
    (out / "RESULTS.md").write_text("\n".join(lines), encoding="utf-8")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--results", type=Path, default=run.OUTPUT)
    parser.add_argument("--output-dir", type=Path)
    parser.add_argument("--include-time-only", action="store_true")
    args = parser.parse_args()
    report(args.results, args.output_dir or args.results, args.include_time_only)
