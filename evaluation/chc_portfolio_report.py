"""Compare proof recovery, per-input costs and error paths on the CHC development split."""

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

from . import chc_baseline as base, chc_layers as bench, chc_layers_report as prev
from . import chc_portfolio as run, chc_report as old, pinned
from .chc_layers_report import delta, line, ms, solved

C, D, E = run.METHODS
ARCHIVED = "archived"
ALL = (ARCHIVED, C, D, E)
NAMES = dict(zip(ALL, ("分层归档", "分层复跑", "按规模选池", "选池 + 前置 BMC"), strict=True))
PAIRS = ((ARCHIVED, C), (ARCHIVED, D), (ARCHIVED, E), (C, D), (D, E), (C, E))
FILES = tuple(m + suffix for m in run.METHODS for suffix in (".csv", ".json"))
FIELDS = ("sha256", "input", "source", "group", "recovery_target", "ice_dt_gap",
          *(f"{m}{suffix}" for m in ALL for suffix in ("", "_ms", "_phase", "_queries")))


def check_rows(ids, method, rows):
    records = {}
    for r in rows:
        h, status = r["sha256"], r["status"]
        if h in records or h not in ids or r["method"] != method or status not in old.STATES:
            raise ValueError("invalid method, status or input")
        elapsed = float(r["elapsed_ms"])
        if not 0 < elapsed <= base.LIMIT_MS or (status == "TIMEOUT" and elapsed != base.LIMIT_MS):
            raise ValueError("invalid charged time")
        if r["import_ms"] and not 0 <= float(r["import_ms"]) <= elapsed:
            raise ValueError("invalid import time")
        if old.decision(r):
            evidence = ("rule-model",) if status == "PROVED" else ("trace", "segments")
            if not r["certificate"] or r["evidence"] not in evidence or not r["import_ms"]:
                raise ValueError("missing or mismatched certificate")
            if any(int(r[k]) < 0 for k in ("queries", "rounds", "samples", "initial_fixed", "added_pairs")):
                raise ValueError("negative count")
            if r["phase"] not in ("ice", "probe", "completion", "retry", "early-bmc"):
                raise ValueError("unrecorded decision phase")
        elif r["certificate"] or r["evidence"]:
            raise ValueError("undecided case with a certificate")
        if r["phase"] == "retry" and method == C:
            raise ValueError("unexpected retry")
        if r["phase"] == "early-bmc":
            if (method != E or status != "VIOLATED" or r["initial_fixed"] != "0"
                    or r["evidence"] != "trace" or r["property_hit"]):
                raise ValueError("incorrect early classification")
            witness = json.loads(r["certificate"])
            if witness["source"] != "bmc" or not 0 <= witness["depth"] <= 16:
                raise ValueError("invalid early trace")
        records[h] = r
    if set(records) != set(ids):
        raise ValueError("missing results")
    return records


def load(root):
    prev.audit(bench.ARCHIVE)
    archived, meta, gap, prior = prev.load(bench.ARCHIVE)
    targets = solved(prior[prev.ORIGINAL], "PROVED") - solved(prior[prev.LAYERED], "PROVED")
    if len(targets) != 4 or archived[prev.LAYERED]["solver_sha256"] != run.SOURCE:
        raise ValueError("recovery cohort or reference changed")
    data = {ARCHIVED: prior[prev.LAYERED]}
    settings = {}
    for m in run.METHODS:
        cfg = json.loads((root / (m+".json")).read_text())
        expected = dict(method=m, runner_sha256=base.sha(Path(run.__file__)),
                        worker_sha256=base.sha(Path(bench.__file__)), timer_sha256=base.sha(Path(base.__file__)),
                        address_space=base.LIMIT_AS, timeout_ms=base.LIMIT_MS, dev_sha256=run.chc26.PARTITIONS["dev"],
                        upstream=run.chc26.src.REVISION, z3_sha256=archived[prev.LAYERED]["z3_sha256"])
        if any(cfg[k] != v for k, v in expected.items()) or not 1 <= cfg["workers"] <= cfg["cpus"]:
            raise ValueError("unexpected runner, version or limits")
        settings[m] = cfg
        data[m] = check_rows(meta, m, old.read_table(root / (m+".csv"), bench.FIELDS))
    shared = [{k: v for k, v in cfg.items() if k not in ("solver_sha256", "method")} for cfg in settings.values()]
    if (shared[0] != shared[1] or shared[0] != shared[2] or settings[C]["solver_sha256"] != run.SOURCE
            or settings[D]["solver_sha256"] != settings[E]["solver_sha256"]):
        raise ValueError("inconsistent snapshots or environment")
    refs = {r["sha256"]: r["label"] for r in old.read_table(old.ARCHIVE/"references.csv", old.REFERENCES)}
    _, _, external = old.load(old.ARCHIVE)
    for h in meta:
        group = {**external[h], **{m: data[m][h] for m in ALL}}
        if old.conflicts(group, refs[h]):
            raise ValueError(f"direction conflict on {h}")
    return settings, meta, gap, targets, data


def losses(data):
    controls = solved(data[ARCHIVED]) | solved(data[C])
    return {D: controls - solved(data[D]), E: (controls | solved(data[D])) - solved(data[E])}


def diagnose(settings, data):
    """Serial checks are additional observations, kept outside the paired estimates."""
    pending = losses(data)
    chosen = pending[D] | pending[E]
    if not chosen:
        return []
    inputs = {h: raw for h, raw in run.chc26.load_dev() if h in chosen}
    extra = []
    for method, ids in pending.items():
        with run.snapshot(method) as package:
            if pinned.fingerprint(package) != settings[method]["solver_sha256"]:
                raise ValueError("solver code changed during the experiment")
            for h in sorted(ids):
                r = bench.evaluate((h, inputs[h]), method=method, package=package)
                extra.append(r)
                print("Serial", method, h[:8], r["status"], flush=True)
    return extra


def replay(data, serial, workers):
    def tasks():
        for h, raw in run.chc26.load_dev():
            rows = [data[m][h] for m in run.METHODS if old.decision(data[m][h])]
            rows.extend(r for r in serial if r["sha256"] == h and old.decision(r))
            if rows:
                yield h, raw, rows

    with run.snapshot(C) as package:
        with ProcessPoolExecutor(workers, mp_context=get_context("spawn")) as pool:
            count = sum(pool.map(partial(old.replay_one, package=package), tasks()))
    expected = sum(len(solved(data[m])) for m in run.METHODS) + sum(map(old.decision, serial))
    if count != expected:
        raise ValueError("incomplete replay")
    print(f"Replayed {count} certificates using {run.COMMIT[:7]}")


def comparison(meta, gap, targets, data):
    for h in sorted(meta):
        row = dict(sha256=h, input=meta[h]["input"], source=meta[h]["source"], group=meta[h]["group"],
                   recovery_target=int(h in targets), ice_dt_gap=int(h in gap))
        for m in ALL:
            result = data[m][h]
            row.update({m: result["status"], m+"_ms": result["elapsed_ms"],
                        m+"_phase": result["phase"], m+"_queries": result["queries"]})
        yield row


def median_field(rows, ids, key):
    return f"{median(float(rows[h][key]) for h in ids):,.1f}" if ids else "—"


def render(settings, meta, gap, targets, data, serial):
    stats = {m: old.measure(list(data[m].values())) for m in ALL}
    proofs = {m: solved(data[m], "PROVED") for m in ALL}
    bugs = {m: solved(data[m], "VIOLATED") for m in ALL}
    safe = set.intersection(*proofs.values())
    errors = set.intersection(*bugs.values())
    cfg = settings[E]
    out = [
        "# CHC-COMP 2026 LIA-Lin 开发集的候选池选择与前置 BMC", "",
        "[逐项对照](comparison.csv) · [原始分层归档](../layers/RESULTS.md) · [分层复跑](layered.csv) · "
        "[按规模选池](hybrid-pool.csv) · [前置 BMC](probe-first.csv) · [串行复测](serial.csv) · "
        "[复现说明](../../../README.md#按规模选择候选池与前置-bmc)", "",
        f"805 个开发程序中，按规模选池恢复 {len(targets & proofs[D])}/4 项，"
        f"再加前置 BMC 恢复 {len(targets & proofs[E])}/4 项。"
        f"最终配置相对原分层归档新增 {len(proofs[E]-proofs[ARCHIVED])} 个证明，"
        f"丢失 {len(proofs[ARCHIVED]-proofs[E])} 个，保留 {len(bugs[E]&bugs[ARCHIVED])}/{len(bugs[ARCHIVED])} 个错误检出。", "",
        "## 四项证明的恢复情况", "",
        "目标取原始基线曾证明、上次分层归档未证明的全部输入。按文件内容 SHA-256 匹配，"
        "四项在上次分层实验中均超时。单元格为本次判定及端到端毫秒数。", "",
        "| 输入 | 摘要前缀 | 分层复跑 | 按规模选池 | 选池 + 前置 BMC |",
        "| --- | --- | --- | --- | --- |",
    ]
    for h in sorted(targets):
        values = [f"{data[m][h]['status']} {float(data[m][h]['elapsed_ms']):.1f}" for m in run.METHODS]
        out.append(line(f"`{meta[h]['input']}`", h[:8], *values))
    out.extend([
        "", "## 全开发集结果", "",
        "| 策略 | 证明 | 检出错误 | 已判定 | 判定率 | 未定 | 超时 | 不支持 | 异常 | 109 项差集中证明 |",
        "| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
    ])
    for m in ALL:
        s, count = stats[m], stats[m]["counts"]
        out.append(line(NAMES[m], len(proofs[m]), len(bugs[m]), s["solved"], old.rate(s["solved"], len(meta)),
                        *(count[k] for k in old.STATES[2:]), len(gap & proofs[m])))
    out.extend([
        "", "| 前版 → 后版 | 保留证明 | 新增证明 | 丢失证明 | 保留检错 | 新增检错 | 丢失检错 | 净增判定 |",
        "| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
    ])
    for a, b in PAIRS:
        out.append(line(f"{NAMES[a]} → {NAMES[b]}", *delta(data[a], data[b], "PROVED"),
                        *delta(data[a], data[b], "VIOLATED"), stats[b]["solved"]-stats[a]["solved"]))
    out.extend([
        "", "各列按判定方向逐项比较。本次运行没有发现相反判定或与已归档的非占位参考方向冲突的判定。"
        "异常和超时计为未解决。", "",
        "## 端到端求解开销", "",
        "| 策略 | 累计秒 | 全集平均秒 | 已判定中位秒 | 共同证明中位秒 | 共同检错中位秒 | PAR-2 秒 |",
        "| --- | ---: | ---: | ---: | ---: | ---: | ---: |",
    ])
    for m in ALL:
        rows, s = data[m], stats[m]
        out.append(line(NAMES[m], f"{s['elapsed']:.2f}", f"{s['mean']/1000:.3f}", ms(rows, solved(rows)),
                        ms(rows, safe), ms(rows, errors), f"{s['par2']/1000:.3f}"))
    out.extend([
        "", f"共同证明为四列均证明的 {len(safe)} 项，共同检错为四列均检出的 {len(errors)} 项。"
        "累计耗时是各独立进程墙钟时间之和。均值计算中超时按 10 秒计，异常按实际耗时计。"
        "PAR-2 中未解决项均按 20 秒计。", "",
        "| 前版 → 后版 | 总时间变化 | 共同证明秒差 | 共同检错秒差 | 新判定秒差 | 回退秒差 | 均未判定秒差 |",
        "| --- | ---: | ---: | ---: | ---: | ---: | ---: |",
    ])
    for a, b in PAIRS:
        prior, after = solved(data[a]), solved(data[b])
        groups = (proofs[a] & proofs[b], bugs[a] & bugs[b], after-prior, prior-after, set(meta)-(prior|after))
        costs = [sum(float(data[b][h]["elapsed_ms"])-float(data[a][h]["elapsed_ms"])
                     for h in sorted(group))/1000 for group in groups]
        out.append(line(f"{NAMES[a]} → {NAMES[b]}", f"{sum(costs)/stats[a]['elapsed']:+.2%}",
                        *(f"{cost:+.2f}" for cost in costs)))
    out.extend([
        "", "各行以两个版本的判定交集与差集分组。秒差取后版累计耗时减去前版累计耗时，负值表示节省时间。", "",
        "## 内部查询与调度", "",
        "| 策略 | 共同证明查询 | 共同证明 ICE 毫秒 | 共同检错查询 | 共同检错 ICE 毫秒 | 共同检错轮数 |",
        "| --- | ---: | ---: | ---: | ---: | ---: |",
    ])
    for m in ALL:
        out.append(line(NAMES[m], *(median_field(data[m], ids, field)
                                    for ids in (safe, errors) for field in ("queries", "ice_ms")),
                        median_field(data[m], errors, "rounds")))
    out.extend([
        "", "以上均为中位数。查询含证明和证伪，不含前端与外层证书校验。ICE 时间扣除穿插及前置 BMC。"
        "超时进程缺失的内部计数未补零。", "",
        "| 策略 | 首轮 ICE 检错 | 第二次 ICE 检错 | 前置 BMC 检错 | 穿插探测检错 | 末尾证伪检错 | 第二次 ICE 证明 |",
        "| --- | ---: | ---: | ---: | ---: | ---: | ---: |",
    ])
    for m in ALL:
        count = Counter(data[m][h]["phase"] for h in bugs[m])
        out.append(line(NAMES[m], *(count[k] for k in ("ice", "retry", "early-bmc", "probe", "completion")),
                        sum(data[m][h]["phase"] == "retry" for h in proofs[m])))
    out.extend([
        "", "| 最终配置检出的错误深度 | 0 | 1～2 | 3～4 | 5～8 | 9～16 | 17 以上 |",
        "| --- | ---: | ---: | ---: | ---: | ---: | ---: |",
    ])
    for label, phase in (("全部", None), ("前置 BMC", "early-bmc")):
        depths = [json.loads(data[E][h]["certificate"])["depth"] for h in bugs[E]
                  if phase is None or data[E][h]["phase"] == phase]
        out.append(line(label, *(sum(lo <= value <= hi for value in depths)
                                 for lo, hi in ((0, 0), (1, 2), (3, 4), (5, 8), (9, 16), (17, float("inf"))))))
    out.extend([
        "", "深度来自最终返回的证书。不同策略可能找到同一程序的不同可行路径。", "",
        "## 回退检查", "",
    ])
    if serial:
        out.extend([
            "按规模选池遗漏任一分层对照已解决的项目，或最终配置遗漏前三列任一已解决的项目时，"
            "对发生回退的配置另做一次相同预算的串行复测。所有主表保留首次结果。", "",
            "| 输入 | 回退配置 | 分层归档 | 分层复跑 | 选池 | 选池 + 前置 BMC | 串行复测 |",
            "| --- | --- | --- | --- | --- | --- | --- |",
        ])
        for r in serial:
            h = r["sha256"]
            out.append(line(f"`{meta[h]['input']}`", NAMES[r["method"]], *(data[m][h]["status"] for m in ALL),
                            f"{r['status']} {float(r['elapsed_ms'])/1000:.3f} s"))
    else:
        out.append("两个新配置都保留了各自对照的全部判定。")
    out.extend([
        "", "## 配置与限制", "",
        f"- 分层复跑从提交 `{run.COMMIT[:7]}` 提取求解器。两个新配置的求解器指纹均为 "
        f"`{cfg['solver_sha256'][:12]}`，完整配置见同名 JSON。每版单独一批，按摘要排序，"
        f"{cfg['workers']} 个并发任务，每次独立进程，10 秒、1 GiB，计入启动、导入、求解和证书检查。",
        "- 按规模选池使用 512 条固定谓词的分界。小池先完整生成差值，若未定且证明预算剩余至少 100 毫秒，"
        "再尝试分层搜索。两次共享 128 轮限制。大池从一元候选开始，继续按反例扩充。",
        "- 最终配置在直接性质验证未成功时，先用最多 500 毫秒做深度 0～16 的增量 BMC。完整检查到 16 且未命中时，"
        "小池的第二次搜索可借用余下墙钟时间，最多给这一轮 2 秒，并为后续证伪留出时间。"
        "有界未命中不构成安全结论。此对照同时改变了探测顺序和重试预算。",
        "- 求解进程只接收匿名输入和方法选择。各配置每项仅测一次，单次超时会受并发与系统负载影响。"
        "开发数据用于选择策略，结果只代表 805 项开发集。",
    ])
    return "\n".join(out) + "\n"


def generated(settings, meta, gap, targets, data, serial):
    if any(r["method"] not in (D, E) for r in serial):
        raise ValueError("unexpected serial method")
    for m, ids in losses(data).items():
        results = check_rows(ids, m, [r for r in serial if r["method"] == m])
        for h, r in results.items():
            if old.decision(r) and not any(r["status"] == data[k][h]["status"] for k in ALL):
                raise ValueError("conflicting serial decision")
    return {"comparison.csv": old.csv_text(FIELDS, comparison(meta, gap, targets, data)),
            "RESULTS.md": render(settings, meta, gap, targets, data, serial)}


def manifest(root):
    files = (*FILES, "serial.csv", "comparison.csv", "RESULTS.md")
    return "".join(f"{base.sha(root/name)}  {name}\n" for name in files)


def archive(root, dest):
    if dest.exists() and any(dest.iterdir()):
        raise FileExistsError("choose an empty archive directory")
    inputs = load(root)
    extra = diagnose(inputs[0], inputs[-1])
    dest.mkdir(parents=True, exist_ok=True)
    (dest/"serial.csv").write_text(old.csv_text(bench.FIELDS, extra), encoding="utf-8")
    serial = list(old.read_table(dest/"serial.csv", bench.FIELDS))
    for name in FILES:
        shutil.copyfile(root/name, dest/name)
    for name, content in generated(*inputs, serial).items():
        (dest/name).write_text(content, encoding="utf-8")
    (dest/"SHA256SUMS").write_text(manifest(dest))


def audit(root, workers=0):
    inputs = load(root)
    serial = list(old.read_table(root/"serial.csv", bench.FIELDS))
    outputs = generated(*inputs, serial)
    if (manifest(root) != (root/"SHA256SUMS").read_text()
            or any((root/name).read_text(encoding="utf-8") != content for name, content in outputs.items())):
        raise ValueError("report or digest mismatch")
    if workers:
        replay(inputs[-1], serial, workers)
    print(f"Audited 805 development inputs x 3 profiles and {len(serial)} serial checks")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", type=Path, default=run.ARCHIVE)
    parser.add_argument("--from-run", type=Path)
    parser.add_argument("--replay", type=int, default=0, metavar="WORKERS")
    args = parser.parse_args()
    if args.replay < 0:
        parser.error("invalid worker count")
    if args.from_run:
        archive(args.from_run, args.archive)
    audit(args.archive, args.replay)
