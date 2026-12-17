"""Pair location-aware profiles, audit regressions and replay original CHC certificates."""

from __future__ import annotations

import argparse
import json
import shutil
import sys
import tempfile
from collections import Counter
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor
from functools import partial
from multiprocessing import get_context
from pathlib import Path
from statistics import median

from . import chc_baseline as base, chc_guarded_report as prev, chc_layers as bench
from . import chc_locations as run, chc_report as old, pinned
from .chc_layers_report import delta, line, solved

C, D, E = run.METHODS
ARCH, LONG = "archived", "long-ice"
ALL = (ARCH, C, D, E)
PAIRS = ((ARCH, C), (ARCH, D), (ARCH, E), (C, D), (C, E), (D, E))
NAMES = {ARCH: "C 归档", C: "C 复跑", D: "D 位置归纳", E: "D+E 位置位集"}
BACKWARD = "location induction verified all three conditions"
MASKS = "location masks verified all three conditions"
RAW = tuple(m + suffix for m in run.METHODS for suffix in (".csv", ".json"))
FIELDS = (*prev.META, *(m + suffix for m in ALL for suffix in ("", "_ms", "_phase", "_queries", "_rounds")),
          "proof_delta", "violation_delta", "D_recheck", "E_recheck", "long_ice")
RECHECK_WORKERS = 4
LONG_WORKERS = 8


def check_rows(ids, method, rows):
    rows = list(rows)
    common = []
    for row in rows:
        if row["method"] != method:
            raise ValueError("incorrect method")
        local = row["phase"] == "location"
        if local != (row["reason"] in (BACKWARD, MASKS)):
            raise ValueError("missing location attribution")
        if local and (method not in (D, E) or row["status"] != "PROVED"
                      or (row["reason"] == MASKS and method != E)):
            raise ValueError("unexpected location proof")
        # The prior validator handles the same timer, certificates, depth
        # limits and trace fields. Only the additional phase differs.
        common.append(dict(row, method=C, phase="ice" if local else row["phase"]))
    prev.check_rows(ids, C, common)
    return {r["sha256"]: r for r in rows}


def load(root):
    prior, info, archived = prev.load(prev.run.ARCHIVE)
    if prior[C]["solver_sha256"] != run.SOURCE:
        raise ValueError("reference changed")
    _, _, external = old.load(old.ARCHIVE)
    refs = {r["sha256"]: r["label"] for r in old.read_table(old.ARCHIVE/"references.csv", old.REFERENCES)}
    settings, data = {}, {ARCH: archived[C]}
    for m in run.METHODS:
        cfg = json.loads((root / (m+".json")).read_text())
        expected = dict(method=m, runner_sha256=base.sha(Path(run.__file__)),
                        settings_sha256=base.sha(Path(run.prev.__file__)),
                        worker_sha256=base.sha(Path(bench.__file__)), timer_sha256=base.sha(Path(base.__file__)),
                        timeout_ms=base.LIMIT_MS, address_space=base.LIMIT_AS, upstream=run.chc26.src.REVISION,
                        dev_sha256=run.chc26.PARTITIONS["dev"], z3_sha256=prior[C]["z3_sha256"])
        if not 1 <= cfg["workers"] <= cfg["cpus"] or any(cfg[k] != v for k, v in expected.items()):
            raise ValueError("unexpected runner, solver or limits")
        settings[m] = cfg
        data[m] = check_rows(info, m, old.read_table(root/(m+".csv"), bench.FIELDS))
    shared = [{k: v for k, v in cfg.items() if k not in ("method", "solver_sha256")} for cfg in settings.values()]
    if (shared[0] != shared[1] or shared[1] != shared[2] or settings[C]["solver_sha256"] != run.SOURCE
            or settings[D]["solver_sha256"] != settings[E]["solver_sha256"]):
        raise ValueError("inconsistent solver snapshots or settings")
    for h in info:
        votes = {**external[h], **{m: data[m][h] for m in ALL}}
        if old.conflicts(votes, refs[h]):
            raise ValueError(f"direction conflict on {h}")
        for m in (D, E):
            row = data[m][h]
            if row["phase"] == "location" and (info[h]["shape"] == "mixed" or
                    (row["reason"] == BACKWARD and info[h]["shape"] != "multi")):
                raise ValueError("invalid relation type for location proof")
    return settings, info, data


def targets(data):
    controls = solved(data[ARCH]) | solved(data[C])
    # Test the extra proof time separately on genuinely new location wins.
    wins = {h for m in (D, E) for h, r in data[m].items() if r["phase"] == "location"} - controls
    return {D: controls - solved(data[D]), E: (controls | solved(data[D])) - solved(data[E]), LONG: wins}


def long_control(item, *, package):
    h, raw = item
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp)/"input.smt2"
        path.write_bytes(raw)
        cmd = ["prlimit", "--core=0", f"--as={base.LIMIT_AS}", "--", sys.executable, "-I", "-B",
               "-c", LONG_WORKER, str(package), str(bench.ROOT), str(path), str(base.LIMIT_MS)]
        row = base.measure(cmd, "quadratic", path.parent)
    row["reason"] = row["reason"].replace(str(package.parent), "<snapshot>").replace(str(bench.ROOT), "<project>")
    row["method"] = LONG
    return dict(sha256=h, **row)


# Change only the proof cap of the pinned C package, in the child process.
LONG_WORKER = """
import sys, json
from pathlib import Path
package, root, path = map(Path, sys.argv[1:4])
sys.path[:0] = [str(package.parent), str(root)]
from loopinv import verify
from evaluation import chc_layers
verify.proof_limit = lambda ms: min(6000, ms)
print(json.dumps(chc_layers.worker("guarded-linear", package, path, int(sys.argv[4]))))
"""


def diagnose(settings, data):
    work = targets(data)
    needed = set.union(*work.values())
    inputs = {h: raw for h, raw in run.chc26.load_dev() if h in needed}
    rows = []
    for m, ids in work.items():
        if not ids:
            continue
        method = C if m == LONG else m
        workers = min(settings[C]["workers"], LONG_WORKERS if m == LONG else RECHECK_WORKERS)
        with run.snapshot(method) as package, ThreadPoolExecutor(workers) as pool:
            if pinned.fingerprint(package) != settings[method]["solver_sha256"]:
                raise ValueError("source changed during the experiment")
            job = (partial(long_control, package=package) if m == LONG
                   else partial(bench.evaluate, method=m, package=package))
            print("Additional checks", m, len(ids), flush=True)
            rows.extend(pool.map(job, [(h, inputs[h]) for h in sorted(ids)]))
    return rows


def replay(data, extra, workers):
    def tasks():
        for h, raw in run.chc26.load_dev():
            rows = [data[m][h] for m in run.METHODS if old.decision(data[m][h])]
            rows.extend(r for r in extra if r["sha256"] == h and old.decision(r))
            if rows:
                yield h, raw, rows
    with run.snapshot(C) as package, ProcessPoolExecutor(workers, mp_context=get_context("spawn")) as pool:
        count = sum(pool.map(partial(old.replay_one, package=package), tasks()))
    if count != sum(len(solved(data[m])) for m in run.METHODS) + sum(map(old.decision, extra)):
        raise ValueError("missing replay")
    print(f"Replayed {count} certificates using frozen {run.COMMIT[:7]}", flush=True)


def stage(row):
    return {BACKWARD: "backward", MASKS: "masks"}.get(row["reason"], row["phase"])


def comparison(info, data, again):
    for h in sorted(info):
        row = info[h].copy()
        for m in ALL:
            r = data[m][h]
            row.update({m: r["status"], m+"_ms": r["elapsed_ms"], m+"_phase": stage(r),
                        m+"_queries": r["queries"], m+"_rounds": r["rounds"]})
        row.update(proof_delta=prev.change(row[C], row[E], "PROVED"),
                   violation_delta=prev.change(row[C], row[E], "VIOLATED"),
                   D_recheck=again.get((D, h), ""), E_recheck=again.get((E, h), ""),
                   long_ice=again.get((LONG, h), ""))
        yield row


def render(settings, info, data, again):
    stats = {m: old.measure(list(data[m].values())) for m in ALL}
    proofs = {m: solved(data[m], "PROVED") for m in ALL}
    bugs = {m: solved(data[m], "VIOLATED") for m in ALL}
    gain, lost = proofs[E]-proofs[C], proofs[C]-proofs[E]
    common = set.intersection(*(proofs[m] for m in run.METHODS))
    violations = set.intersection(*(bugs[m] for m in run.METHODS))
    work = targets(data)
    workers = settings[C]["workers"]
    out = [
        "# CHC-COMP 2026 LIA-Lin 开发集的位置归纳与位集搜索", "",
        f"冻结 C 本轮证明 {len(proofs[C])} 项。D+E 证明 {len(proofs[E])} 项，"
        f"新增 {len(gain)}、丢失 {len(lost)}、净变化 {len(gain)-len(lost):+d}。"
        f"错误检出新增 {len(bugs[E]-bugs[C])}、丢失 {len(bugs[C]-bugs[E])}。"
        f"累计耗时相对同批 C 变化 {stats[E]['elapsed']/stats[C]['elapsed']-1:+.2%}。", "",
        "[逐程序对照](comparison.csv) · [C 复跑](guarded-linear.csv) · [D](location-ice.csv) · "
        "[D+E](location-masks.csv) · [回退与时限复测](checks.csv) · [此前归档](../guarded/RESULTS.md)", "",
        f"主对照为 `{run.COMMIT[:7]}` 中的 `guarded-linear`。三轮使用相同的 805 项去重开发集，按输入摘要排序，"
        f"{workers} 个并行槽，每项独立进程、10 秒、1 GiB。只传入匿名程序与算法配置。"
        "历史结果和程序族标签仅用于事后配对。最终留出集未运行。",
        "",
        "D 和 D+E 都先执行 C 的性质检查、前置 BMC 和普通 ICE。仍未判定时，从剩余时间中最多分配三分之二、"
        "上限 4 秒给新阶段。D 对多关系程序做关系合成和反向安全条件传播，最多 1.5 秒。"
        "D+E 在 D 未成功时对保留位置做按位集选择的 ICE，也处理纯整数单关系。"
        "单关系混合程序继续使用 C。最后的错误路径搜索共享同一墙钟时限。",
        "",
        "## 总体结果", "",
        "| 方法 | 证明 | 错误检出 | 已判定 | 解决率 | 超时 | 内存不足 | 其他未定 | 累计秒 | 每项均值 ms | PAR-2 ms |",
        "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|"]
    for m in ALL:
        r = stats[m]
        timeouts = r["counts"]["TIMEOUT"]
        oom = sum(old.reason(v) == "内存不足" for v in data[m].values() if v["status"] == "ERROR")
        out.append(line(NAMES[m], len(proofs[m]), len(bugs[m]), r["solved"], old.rate(r["solved"], len(info)),
                        timeouts, oom, len(info)-r["solved"]-timeouts-oom, f"{r['elapsed']:.2f}",
                        f"{r['mean']:.1f}", f"{r['par2']:.1f}"))
    out += ["", "累计秒是各程序进程墙钟耗时之和，含启动、导入、搜索和原始规则重放。"
            "超时计 10 秒，提前退出按实际耗时。PAR-2 对未判定项统一计 20 秒。", "",
            "## 逐项收益与回退", "",
            "| 对照 → 新配置 | 保留证明 | 新增证明 | 丢失证明 | 保留错误检出 | 新增检出 | 丢失检出 | 耗时变化 |",
            "|---|---:|---:|---:|---:|---:|---:|---:|"]
    for a, b in PAIRS:
        out.append(line(f"{NAMES[a]} → {NAMES[b]}", *delta(data[a], data[b], "PROVED"),
                        *delta(data[a], data[b], "VIOLATED"), f"{stats[b]['elapsed']/stats[a]['elapsed']-1:+.2%}"))

    groups = [("多关系", {h for h in info if info[h]["shape"] == "multi"}),
              ("单关系纯整数", {h for h in info if info[h]["shape"] == "integer"}),
              ("单关系含布尔", {h for h in info if info[h]["shape"] == "mixed"})]
    remaining = {h for h in info if info[h]["prior_gap"] and h not in proofs[ARCH]}
    groups.extend([("历史差集中 C 归档仍未证明", remaining),
                   ("其中多关系", remaining & groups[0][1]),
                   ("其中单关系纯整数", remaining & groups[1][1])])
    out += ["", "| 程序集合 | 数量 | C 归档证明 | C 复跑证明 | D 证明 | D+E 证明 | 相对复跑新增 | 丢失 |",
            "|---|---:|---:|---:|---:|---:|---:|---:|"]
    for name, ids in groups:
        out.append(line(name, len(ids), *(len(proofs[m] & ids) for m in ALL), len(ids & gain), len(ids & lost)))
    out += ["", "后三行是上一轮 C 未覆盖的历史 Spacer 或 Golem 证明差集的子集，不与前三行相加。", "",
            "## 相同成功集合的开销", "",
            "| 方法 | 共同证明数 | 证明累计秒 | 中位 ms | 证明查询数 | 共同检出数 | 检出累计秒 | 中位 ms | 检出查询数 |",
            "|---|---:|---:|---:|---:|---:|---:|---:|---:|"]

    def metrics(m, ids):
        ts = [float(data[m][h]["elapsed_ms"]) for h in sorted(ids)]
        return (len(ids), f"{sum(ts)/1000:.2f}", f"{median(ts):.1f}" if ts else "—",
                sum(int(data[m][h]["queries"]) for h in ids))

    for m in run.METHODS:
        out.append(line(NAMES[m], *metrics(m, common), *metrics(m, violations)))
    out += ["", "只对三轮都成功的程序比较查询次数。计数包括求解阶段显式的 SMT 检查，"
            "不包含量词消去内部操作、位运算、前端等价检查和最终证书重放。超时输入通常没有完整查询记录。",
            "", "## D+E 与同批 C 的耗时分解", "",
            "| 按最终判定分组 | 项数 | C 累计秒 | D+E 累计秒 | 差值秒 |",
            "|---|---:|---:|---:|---:|"]
    before, after = solved(data[C]), solved(data[E])
    for label, ids in (("共同证明", proofs[E] & proofs[C]), ("共同检出", bugs[E] & bugs[C]),
                       ("新增判定", after-before), ("丢失判定", before-after),
                       ("两轮均未判定", set(info)-(before | after))):
        if not ids:
            continue
        a, b = (sum(float(data[m][h]["elapsed_ms"]) for h in sorted(ids))/1000 for m in (C, E))
        out.append(line(label, len(ids), f"{a:.2f}", f"{b:.2f}", f"{b-a:+.2f}"))
    out += ["", "差值按 D+E 减去 C 计算。计时包含首轮 ICE，负数表示这组程序总耗时减少。"
            "各组均使用相同的输入配对，两轮均超时的程序按同样的 10 秒计费。", "",
            "## 新证明来自哪一步", "",
            "| 配置与阶段 | 全部证明 | 其中相对复跑新增 | 其中相对归档新增 | 端到端中位 ms |",
            "|---|---:|---:|---:|---:|"]
    for m in (D, E):
        for name, label in (("backward", "位置归纳"), ("masks", "位置位集"), ("prior", "原有流程")):
            if m == D and name == "masks":
                continue
            ids = {h for h in proofs[m] if (stage(data[m][h]) == name if name != "prior"
                                            else data[m][h]["phase"] != "location")}
            out.append(line(f"{NAMES[m]} / {label}", len(ids), len(ids-proofs[C]),
                            len(ids-proofs[ARCH]), metrics(m, ids)[2]))
    out += ["", "位置位集还使用从状态样本的仿射包得到的等式候选。阶段计数按最终证书来源划分。"
            "单次运行中的差异也受调度和计时波动影响。", "",
            "| D+E 相对同批 C 新增的程序族 | 新增 | 位置归纳 | 位集 | 原有流程 |",
            "|---|---:|---:|---:|---:|"]
    for family, n in Counter(info[h]["family"] for h in sorted(gain)).most_common():
        ids = {h for h in gain if info[h]["family"] == family}
        counts = Counter(stage(data[E][h]) for h in ids)
        out.append(line(family, n, counts["backward"], counts["masks"], n-counts["backward"]-counts["masks"]))

    out += ["", "## 补充复测", ""]
    for m in (D, E):
        if not work[m]:
            out.append(f"- {NAMES[m]} 保留了前序配置及 C 归档的全部判定，无需复测回退项。")
            continue
        n = sum(again[m, h] in old.DECISIONS for h in work[m])
        out.append(f"- {NAMES[m]} 相对前序版本和 C 归档共丢失 {len(work[m])} 项判定，"
                   f"最多 {min(workers, RECHECK_WORKERS)} 项并行复测后恢复 {n} 项。")
    recovered = sum(again[LONG, h] == "PROVED" for h in work[LONG])
    out += [f"- 历史和同批 C 均未解出、由 D 或 D+E 新阶段证明的 {len(work[LONG])} 项中，"
            f"{recovered} 项在放宽 C 的 ICE 上限后也得到证明，"
            f"超时 {sum(again[LONG, h] == 'TIMEOUT' for h in work[LONG])} 项，"
            f"进程错误 {sum(again[LONG, h] == 'ERROR' for h in work[LONG])} 项。",
            "",
            f"放宽实验只将冻结 C 的首轮 ICE 上限从 2 秒改为 6 秒，重试额度仍由原调度逻辑计算。"
            f"每项外部时限仍为 10 秒、1 GiB，最多 {min(workers, LONG_WORKERS)} 项并行。"
            "该子集按结果选取，只用于解释收益，不能外推完整开发集成绩。复测不改写正式结果。",
            "",
            "## 判定发生变化的输入", "",
            "表中 backward 代表位置归纳，masks 代表位置位集。复测的逐项结果见 comparison.csv。", "",
            "| 输入 | C 归档 | C 复跑 | D | D+E | D+E 阶段 | 放宽 C |",
            "|---|---|---|---|---|---|---|"]
    for h in sorted(info, key=lambda h: info[h]["input"]):
        if len({data[m][h]["status"] for m in ALL}) == 1 or not any(old.decision(data[m][h]) for m in ALL):
            continue
        out.append(line("`"+info[h]["input"]+"`", *(data[m][h]["status"] for m in ALL),
                        stage(data[E][h]) or "—", again.get((LONG, h), "—")))
    out += ["", "正式评测与复测返回的证明和错误路径均由冻结的 C 验证器在原始程序上独立重放。", ""]
    return "\n".join(out)


def generated(inputs, extra):
    settings, info, data = inputs
    work = targets(data)
    expected = [(m, h) for m, ids in work.items() for h in sorted(ids)]
    if [(r["method"], r["sha256"]) for r in extra] != expected:
        raise ValueError("unpaired regression or timing controls")
    for m, ids in work.items():
        check_rows(ids, m, (r for r in extra if r["method"] == m))
    for r in extra:
        decisions = {data[m][r["sha256"]]["status"] for m in ALL}
        if old.decision(r) and r["status"] not in decisions:
            raise ValueError("opposite decision in supplementary checks")
    again = {(r["method"], r["sha256"]): r["status"] for r in extra}
    return {"comparison.csv": old.csv_text(FIELDS, comparison(info, data, again)),
            "RESULTS.md": render(settings, info, data, again)}


def manifest(root):
    files = (*RAW, "checks.csv", "comparison.csv", "RESULTS.md")
    return "".join(f"{base.sha(root/name)}  {name}\n" for name in files)


def archive(root, dest, workers):
    if dest.exists() and any(dest.iterdir()):
        raise FileExistsError("choose an empty archive directory")
    inputs = load(root)
    extra = diagnose(inputs[0], inputs[-1])
    dest.mkdir(parents=True, exist_ok=True)
    (dest/"checks.csv").write_text(old.csv_text(bench.FIELDS, extra), encoding="utf-8")
    extra = list(old.read_table(dest/"checks.csv", bench.FIELDS))
    replay(inputs[-1], extra, workers)
    for name in RAW:
        shutil.copyfile(root/name, dest/name)
    for name, text in generated(inputs, extra).items():
        (dest/name).write_text(text, encoding="utf-8")
    (dest/"SHA256SUMS").write_text(manifest(dest))


def audit(root, workers=0):
    inputs = load(root)
    extra = list(old.read_table(root/"checks.csv", bench.FIELDS))
    files = generated(inputs, extra)
    if (manifest(root) != (root/"SHA256SUMS").read_text()
            or any((root/name).read_text(encoding="utf-8") != v for name, v in files.items())):
        raise ValueError("archive mismatch")
    if workers:
        replay(inputs[-1], extra, workers)
    print(f"Audited 805 inputs x 3 methods and {len(extra)} supplementary checks")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", type=Path, default=run.ARCHIVE)
    parser.add_argument("--from-run", type=Path)
    parser.add_argument("--replay", action="store_true")
    parser.add_argument("--workers", type=int, default=8)
    args = parser.parse_args()
    if args.workers < 1:
        parser.error("workers must be positive")
    if args.from_run:
        archive(args.from_run, args.archive, args.workers)
    audit(args.archive, args.workers if args.replay else 0)
