"""Audit and compare all paired development decisions against the frozen run."""

from __future__ import annotations

import argparse
import json
import shutil
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from functools import partial
from multiprocessing import get_context
from pathlib import Path
from statistics import median

from . import chc26, chc_baseline as base, chc_gap, chc_layers as bench, chc_report as old, pinned

ORIGINAL = "archive"
FRESH, Q, LAYERED = bench.METHODS
ALL = (ORIGINAL, *bench.METHODS)
NAMES = {ORIGINAL: "原始归档", FRESH: "原版复跑", Q: "独立 Q", LAYERED: "独立 Q + 分层"}
PAIRS = ((ORIGINAL, FRESH), (ORIGINAL, Q), (ORIGINAL, LAYERED),
         (FRESH, Q), (FRESH, LAYERED), (Q, LAYERED))
FILES = tuple(f"{m}.{ext}" for m in bench.METHODS for ext in ("csv", "json"))
CHANGES = ("sha256", "input", "source", "group", "ice_dt_gap",
           *(k for m in ALL for k in (m, m+"_ms")), "property_hit", "initial_fixed", "added_pairs")


def check_rows(ids, method, records):
    rows = {}
    for row in records:
        h, status = row["sha256"], row["status"]
        if h in rows or h not in ids or row["method"] != method or status not in old.STATES:
            raise ValueError("invalid input, duplicate, profile or status")
        elapsed = float(row["elapsed_ms"])
        if not 0 < elapsed <= base.LIMIT_MS or (status == "TIMEOUT" and elapsed != base.LIMIT_MS):
            raise ValueError("invalid elapsed time")
        if row["import_ms"] and not 0 <= float(row["import_ms"]) <= elapsed:
            raise ValueError("invalid import time")
        if status in old.DECISIONS:
            expected = ("rule-model",) if status == "PROVED" else ("trace", "segments")
            if not row["certificate"] or row["evidence"] not in expected or not row["import_ms"]:
                raise ValueError("missing or mismatched certificate")
            if method != FRESH and (not row["initial_fixed"] or not row["added_pairs"]):
                raise ValueError("missing candidate counts")
        elif row["certificate"] or row["evidence"]:
            raise ValueError("certificate on an undecided input")
        if row["property_hit"] and (status != "PROVED" or row["property_hit"] not in ("Q", "P_or_Q")
                                    or row["initial_fixed"] != "0" or row["added_pairs"] != "0"):
            raise ValueError("invalid property hit")
        if int(row["added_pairs"] or 0) and method != LAYERED:
            raise ValueError("pair expansion in a non-layered method")
        rows[h] = row
    if set(rows) != set(ids):
        raise ValueError("missing development cases")
    return rows


def load(root):
    old.audit(old.ARCHIVE)
    original, meta, table = old.load(old.ARCHIVE)
    data = {ORIGINAL: {h: g["quadratic"] for h, g in table.items()}}
    configs = {}
    for method in bench.METHODS:
        config = json.loads((root/(method+".json")).read_text())
        required = dict(method=method, runner_sha256=base.sha(Path(bench.__file__)),
                        timer_sha256=original["runner_sha256"], dev_sha256=chc26.PARTITIONS["dev"],
                        upstream=chc26.src.REVISION, timeout_ms=base.LIMIT_MS, address_space=base.LIMIT_AS,
                        z3_sha256=original["z3_sha256"])
        if any(config[k] != v for k, v in required.items()) or not 1 <= config["workers"] <= config["cpus"]:
            raise ValueError("unexpected sources or configuration")
        configs[method] = config
        data[method] = check_rows(meta, method, old.read_table(root/(method+".csv"), bench.FIELDS))
    common = [{k: v for k, v in c.items() if k not in ("method", "solver_sha256")} for c in configs.values()]
    if (any(c != common[0] for c in common) or configs[FRESH]["solver_sha256"] != base.SOURCE
            or configs[Q]["solver_sha256"] != configs[LAYERED]["solver_sha256"]):
        raise ValueError("inconsistent environment or source fingerprints")
    labels = {r["sha256"]: r["label"] for r in old.read_table(old.ARCHIVE/"references.csv", old.REFERENCES)}
    for h in table:
        group = {**table[h], **{m: data[m][h] for m in ALL}}
        if old.conflicts(group, labels[h]):
            raise ValueError(f"conflicting conclusions for {h}")
    return configs, meta, set(chc_gap.select_gap(table)), data


def comparison(meta, gap, data):
    for h in sorted(meta):
        row = dict(sha256=h, input=meta[h]["input"], source=meta[h]["source"],
                   group=meta[h]["group"], ice_dt_gap=int(h in gap))
        for method in ALL:
            row[method] = data[method][h]["status"]
            row[method+"_ms"] = data[method][h]["elapsed_ms"]
        for key in ("property_hit", "initial_fixed", "added_pairs"):
            row[key] = data[LAYERED][h][key]
        yield row


def loss_ids(data):
    prior = solved(data[ORIGINAL]) | solved(data[FRESH])
    return {Q: prior - solved(data[Q]), LAYERED: (prior | solved(data[Q])) - solved(data[LAYERED])}


def diagnose(configs, data):
    """Once per lost decision of a new method. Never overwrite primary rows."""
    losses = loss_ids(data)
    chosen = losses[Q] | losses[LAYERED]
    if not chosen:
        return []
    inputs = {h: raw for h, raw in chc26.load_dev() if h in chosen}
    extra = []
    for m, ids in losses.items():
        with bench.snapshot(m) as package:
            if pinned.fingerprint(package) != configs[m]["solver_sha256"]:
                raise ValueError("solver changed between timed and serial runs")
            for h in sorted(ids):
                extra.append(bench.evaluate((h, inputs[h]), method=m, package=package))
                print("Serial", m, h[:8], extra[-1]["status"], flush=True)
    return extra


def replay(data, workers, serial):
    # Use the unmodified pre-experiment front end to catch printer regressions.
    def jobs():
        for h, raw in chc26.load_dev():
            certificates = [data[m][h] for m in bench.METHODS if old.decision(data[m][h])]
            certificates.extend(r for r in serial if r["sha256"] == h and old.decision(r))
            if certificates:
                yield h, raw, certificates

    with pinned.package(commit=base.COMMIT, source_sha256=base.SOURCE) as package:
        with ProcessPoolExecutor(workers, mp_context=get_context("spawn")) as pool:
            count = sum(pool.map(partial(old.replay_one, package=package), jobs()))
    expected = sum(old.decision(r) for m in bench.METHODS for r in data[m].values())
    if count != expected + sum(old.decision(r) for r in serial):
        raise ValueError("incomplete certificate replay")
    print(f"Replayed {count} certificates with the frozen checker")


def solved(rows, status=None):
    return {h for h, r in rows.items() if (r["status"] == status if status else old.decision(r))}


def delta(a, b, status):
    before, after = solved(a, status), solved(b, status)
    return len(before & after), len(after-before), len(before-after)


def ms(rows, ids):
    return f"{median(float(rows[h]['elapsed_ms']) for h in ids)/1000:.3f}" if ids else "—"


def line(*values):
    return "| " + " | ".join(map(str, values)) + " |"


def render(configs, meta, gap, data, serial):
    n = len(meta)
    settings = configs[LAYERED]
    overall = {m: old.measure(list(rows.values())) for m, rows in data.items()}
    common = set.intersection(*(solved(data[m]) for m in ALL))
    all_proofs = {m: solved(rows, "PROVED") for m, rows in data.items()}
    all_bugs = {m: solved(rows, "VIOLATED") for m, rows in data.items()}
    answer = data[LAYERED]
    extra = all_proofs[LAYERED] - all_proofs[ORIGINAL]
    lost = all_proofs[ORIGINAL] - all_proofs[LAYERED]
    retained = all_bugs[LAYERED] & all_bugs[ORIGINAL]
    lines = [
        "# CHC-COMP 2026 LIA-Lin 开发集上的独立性质验证与分层候选生成", "",
        "[805 项逐例对照](comparison.csv) · [原版复跑](quadratic.csv) · [独立 Q](independent-q.csv) · "
        "[独立 Q + 分层](layered.csv) · [原始归档](../baseline/RESULTS.md) · "
        "[109 项诊断](../ice-gap/RESULTS.md) · [复现说明](../../../README.md#独立性质验证与分层候选生成)", "",
        f"完整开发集共 {n} 项。与原始归档相比，独立 Q + 分层新增 {len(extra)} 个证明，丢失 {len(lost)} 个证明，"
        f"保留 {len(retained)}/{len(all_bugs[ORIGINAL])} 个错误检出。新增证明中，"
        f"{len(extra & gap)} 项来自先前的 ICE-DT 差集，{len(extra - gap)} 项来自其余开发程序。", "",
        "## 端到端结果", "",
        "| 版本 | 证明 | 检出错误 | 已判定 | 判定率 | 未定 | 超时 | 不支持 | 异常 |",
        "| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    for method in ALL:
        s = overall[method]
        counts = s["counts"]
        lines.append(line(NAMES[method], counts["PROVED"], counts["VIOLATED"], s["solved"],
                          old.rate(s["solved"], n), *(counts[k] for k in old.STATES[2:])))
    lines.extend([
        "", "## 对同一输入逐项比较", "",
        "| 前版 → 后版 | 保留证明 | 新增证明 | 丢失证明 | 保留错误 | 新检出错误 | 丢失错误 | 净增判定 |",
        "| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
    ])
    for a, b in PAIRS:
        lines.append(line(f"{NAMES[a]} → {NAMES[b]}", *delta(data[a], data[b], "PROVED"),
                          *delta(data[a], data[b], "VIOLATED"), overall[b]["solved"]-overall[a]["solved"]))
    lines.extend([
        "", "按原始 SMT-LIB 字节的 SHA-256 配对。新增和丢失以判定方向分别计算。"
        "程序间没有相反结论，也没有与归档中可用参考方向冲突的判定。"
        "每个配置每项独立运行一次，原始归档与本次原版复跑的差异可用于观察波动。", "",
        "## 求解开销", "",
        "| 版本 | 累计秒 | 全集平均秒 | 已判定中位秒 | 共同判定中位秒 | 共同证明中位秒 | 共同检错中位秒 | PAR-2 秒 |",
        "| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
    ])
    safe = common & all_proofs[ORIGINAL]
    bugs = common & all_bugs[ORIGINAL]
    for method in ALL:
        s = overall[method]
        rows = data[method]
        lines.append(line(NAMES[method], f"{s['elapsed']:.2f}", f"{s['mean']/1000:.3f}",
                          ms(rows, solved(rows)), ms(rows, common), ms(rows, safe), ms(rows, bugs),
                          f"{s['par2']/1000:.3f}"))
    lines.extend([
        "", f"共同判定取四列交集，共 {len(common)} 项，其中安全 {len(safe)} 项、错误 {len(bugs)} 项。"
        "累计时间为逐进程墙钟之和。超时记 10 秒，未定和异常按实际耗时计入均值。"
        "PAR-2 对所有未判定项统一计 20 秒后取全集平均。", "",
        "| 版本 | 0.25 秒内 | 1 秒内 | 3 秒内 | 5 秒内 | 10 秒内 |",
        "| --- | ---: | ---: | ---: | ---: | ---: |",
    ])
    for m in ALL:
        times = [float(r["elapsed_ms"]) for r in data[m].values() if old.decision(r)]
        lines.append(line(NAMES[m], *(sum(t <= cap for t in times) for cap in (250, 1000, 3000, 5000, 10000))))
    lines.extend([
        "", "各列只统计本次 10 秒运行中已经完成判定的项。改变实际时限也会影响调度。", "",
        "### 相同输入上的内部开销", "",
        "| 版本 | 共同判定查询中位数 | 共同证明查询中位数 | 共同检错查询中位数 | 共同证明 ICE 中位毫秒 | 共同检错 ICE 中位毫秒 |",
        "| --- | ---: | ---: | ---: | ---: | ---: |",
    ])
    for m in bench.METHODS:
        def middle(ids, key):
            return f"{median(float(data[m][h][key]) for h in ids):.2f}" if ids else "—"
        lines.append(line(NAMES[m], middle(common, "queries"), middle(safe, "queries"),
                          middle(bugs, "queries"), middle(safe, "ice_ms"), middle(bugs, "ice_ms")))
    lines.extend([
        "", "这里沿用上表的共同判定交集。查询数取组合求解器内部记录，含证明与证伪，不含前端导入和外层证书检查。"
        "ICE 时间扣除穿插证伪。原始归档未记录这些字段，表中只列本次复测。", "",
        "### 时间变化的来源", "",
        "| 前版 → 后版 | 总耗时变化 | 共同判定秒差 | 新判定秒差 | 丢失判定秒差 | 均未判定秒差 |",
        "| --- | ---: | ---: | ---: | ---: | ---: |",
    ])
    for a, b in PAIRS:
        before, after = solved(data[a]), solved(data[b])
        parts = (before & after, after-before, before-after, set(meta)-(before | after))
        diff = [sum(float(data[b][h]["elapsed_ms"])-float(data[a][h]["elapsed_ms"])
                    for h in sorted(ids))/1000 for ids in parts]
        lines.append(line(f"{NAMES[a]} → {NAMES[b]}", f"{sum(diff)/overall[a]['elapsed']:+.2%}",
                          *(f"{v:+.2f}" for v in diff)))
    lines.extend([
        "", "各对配置分别分组，后版累计耗时减去前版累计耗时，负数表示节省时间。"
        "新判定节省的时间可能来自避免超时。共同判定列反映相同任务的成本变化。", "",
        "## 哪些输入发生变化", "",
        "| 来源 | 输入 | 原始证明 | 复跑证明 | 独立 Q 证明 | 分层证明 | 分层新增 | 分层丢失 | 分层检错 |",
        "| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
    ])
    for origin, count in Counter(c["source"] for c in meta.values()).most_common():
        ids = {h for h, c in meta.items() if c["source"] == origin}
        lines.append(line(origin, count, *(len(ids & all_proofs[m]) for m in ALL),
                          len(ids & extra), len(ids & lost), len(ids & all_bugs[LAYERED])))
    lines.extend([
        "", "新增和丢失均相对原始归档。开发集已参与算法设计，来源分布不均，"
        "效果不能直接外推至最终留出集。", "",
        "| 版本 | 109 项中证明 | 其余项目中证明 | Q 直接命中 | P ∨ Q 命中 | 扩展过二元边界 | 扩展后证明 |",
        "| --- | ---: | ---: | ---: | ---: | ---: | ---: |",
    ])
    for m in ALL:
        hits = Counter(r.get("property_hit") for r in data[m].values())
        expanded = {h for h, r in data[m].items() if int(r.get("added_pairs") or "0")}
        details = ((hits["Q"], hits["P_or_Q"], len(expanded), len(expanded & all_proofs[m]))
                   if m in (Q, LAYERED) else ("—",)*4)
        lines.append(line(NAMES[m], len(gap & all_proofs[m]), len(all_proofs[m]-gap), *details))
    lines.extend([
        "", "Q 和 P ∨ Q 的命中覆盖整个开发集，包含原来就可打印的公式。扩展次数只统计进程返回的记录，"
        "超时前未返回的字段留空。扩展后证明表示该项增补过二元谓词，最终证书也可能使用其他生成器。", "",
        "| 前版 → 后版 | 新证明 | 其中来自 109 项 | 其中 Q 命中 | 其中扩展过二元边界 | 涉及的划分组 |",
        "| --- | ---: | ---: | ---: | ---: | ---: |",
    ])
    for a, b in ((ORIGINAL, Q), (Q, LAYERED), (ORIGINAL, LAYERED)):
        gained = all_proofs[b]-all_proofs[a]
        lines.append(line(f"{NAMES[a]} → {NAMES[b]}", len(gained), len(gained & gap),
                          sum(data[b][h]["property_hit"] == "Q" for h in gained),
                          sum(int(data[b][h]["added_pairs"]) > 0 for h in gained),
                          len({meta[h]["group"] for h in gained})))
    lines.extend([
        "", "## 需关注的回退", "",
    ])
    regressions = sorted(set.union(*(solved(data[m]) for m in (ORIGINAL, FRESH, Q))) - solved(answer))
    if regressions:
        lines.extend(["任一先前版本能判定、分层版未能判定的全部输入。", "",
                      "| 输入 | 摘要前缀 | 原始归档 | 原版复跑 | 独立 Q | 分层版 |",
                      "| --- | --- | --- | --- | --- | --- |"])
        for h in regressions:
            lines.append(line(f"`{meta[h]['input']}`", h[:8], *(data[m][h]["status"] for m in ALL)))
    else:
        lines.append("分层版保留了前三列所有已判定项。")
    if serial:
        lines.extend([
            "", "### 回退项的单进程复测", "",
            "独立 Q 遗漏任一原版已判定的输入，或分层版遗漏前三列任一已判定的输入时，"
            "对发生回退的配置单独串行复测一次，仍限 10 秒和 1 GiB。"
            "此表只检查该次失败能否复现，不能单独确定原因。[复测记录及证书](serial.csv)", "",
            "| 输入 | 方法 | 主实验 | 串行复测 | 串行耗时（秒） |",
            "| --- | --- | --- | --- | ---: |",
        ])
        for r in serial:
            h, m = r["sha256"], r["method"]
            lines.append(line(f"`{meta[h]['input']}`", NAMES[m], data[m][h]["status"], r["status"],
                              f"{float(r['elapsed_ms'])/1000:.3f}"))
    lines.extend([
        "", "## 实验设计", "",
        "- 仅由 `chc26.load_dev()` 读取开发程序。进程只接收匿名 SMT-LIB 和配置。运行结束后按摘要关联参考方向与分组。",
        f"- 原版使用冻结代码 `{base.COMMIT[:7]}` 的 `quadratic`。新配置使用同一份求解器快照 "
        f"`{settings['solver_sha256'][:12]}`，各配置详情见同名 JSON。",
        "- 独立 Q 允许在入口条件不能精确打印时单独检查安全性质，P ∨ Q 仍要求两者都能打印。"
        "两种候选都检查真实入口、归纳保持和出口。其余候选生成与证伪调度保持原样。",
        "- 分层版继承独立 Q。先加入固定池的一元部分和原有程序谓词。"
        "合取无法拟合 ICE 历史时，在样本上筛选变量和与差的阈值，按需加入选择变量并重放历史。"
        "后续的同余、分支、线性拟合与证伪阶段仍共享原有预算。",
        f"- 三次复测按表中顺序分批执行，批内按输入摘要排序，{settings['workers']} 个并发任务。"
        "每项独立进程、10 秒墙钟、1 GiB 地址空间。包含启动、导入、求解、证书校验和退出，"
        "不包含离线复核。异常保留在表内。每一项证明或错误路径都在预算内核验，"
        "压缩轨迹在等价的关系式转移上复核。", "",
        "原始归档在此前四方法轮换评测中获得。本次三组复跑采用相同资源配置，"
        "批次负载与单次计时可能影响接近时限的结果。"
    ])
    return "\n".join(lines) + "\n"


def generated(configs, meta, gap, data, serial):
    if any(r["method"] not in (Q, LAYERED) for r in serial):
        raise ValueError("unexpected serial profile")
    for method, ids in loss_ids(data).items():
        records = check_rows(ids, method, [r for r in serial if r["method"] == method])
        for h, row in records.items():
            if old.decision(row) and not any(data[m][h]["status"] == row["status"] for m in ALL):
                raise ValueError("conflicting serial decision")
    return {"comparison.csv": old.csv_text(CHANGES, comparison(meta, gap, data)),
            "RESULTS.md": render(configs, meta, gap, data, serial)}


def manifest(root):
    files = (*FILES, "serial.csv", "comparison.csv", "RESULTS.md")
    return "".join(f"{base.sha(root/name)}  {name}\n" for name in files)


def archive(root, dest):
    if dest.exists() and any(dest.iterdir()):
        raise FileExistsError("choose an empty archive directory")
    configs, meta, gap, data = load(root)
    extra = diagnose(configs, data)
    dest.mkdir(parents=True, exist_ok=True)
    (dest/"serial.csv").write_text(old.csv_text(bench.FIELDS, extra))
    serial = list(old.read_table(dest/"serial.csv", bench.FIELDS))
    files = generated(configs, meta, gap, data, serial)
    for name in FILES:
        shutil.copyfile(root/name, dest/name)
    for name, content in files.items():
        (dest/name).write_text(content, encoding="utf-8")
    (dest/"SHA256SUMS").write_text(manifest(dest))


def audit(root, workers=0):
    configs, meta, gap, data = load(root)
    serial = list(old.read_table(root/"serial.csv", bench.FIELDS))
    files = generated(configs, meta, gap, data, serial)
    if (manifest(root) != (root/"SHA256SUMS").read_text()
            or any((root/name).read_text(encoding="utf-8") != content for name, content in files.items())):
        raise ValueError("diagnostic table, report or checksums changed")
    if workers:
        replay(data, workers, serial)
    print(f"Audited {len(data[FRESH])} development inputs x {len(bench.METHODS)} profiles")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--from-run", type=Path)
    parser.add_argument("--archive", type=Path, default=bench.ARCHIVE)
    parser.add_argument("--replay", type=int, default=0, metavar="WORKERS")
    args = parser.parse_args()
    if args.replay < 0:
        parser.error("negative replay worker count")
    if args.from_run:
        archive(args.from_run, args.archive)
    audit(args.archive, args.replay)


if __name__ == "__main__":
    main()
