"""Paired local/compact ICE measurements, regression checks and frozen certificate replay."""

from __future__ import annotations

import argparse
import json
import shutil
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor
from contextlib import ExitStack
from functools import partial
from multiprocessing import get_context
from pathlib import Path
from statistics import median

from . import chc_layers as bench, chc_baseline as base, chc_report as old, pinned
from . import chc_separators as run, chc_stable_gap as gap, chc_stable_samples as samples
from . import chc_ranked_report as previous, chc_native_gap as native
from .chc_layers_report import delta, line, solved
from .chc_guarded_report import change

E, A, B = run.METHODS
ARCH = "archived"
ALL = ARCH, E, A, B
NAMES = {ARCH: "E 归档", E: "E 同批复跑", A: "A 位置内析取", B: "A+B 子句重选"}
LOCAL = "local disjunction search verified all three conditions"
COMPACT = "compact separator search verified all three conditions"
RAW = tuple(m + suffix for m in run.METHODS for suffix in (".csv", ".json"))
TRIALS = 3
WORKERS = 6
EXTRA = (*bench.FIELDS, "trial")
FIELDS = ("sha256", "input", "family", "group", "shape", "previous_gap", "cause",
          *(m + suffix for m in ALL for suffix in ("", "_ms", "_phase", "_queries", "_rounds")),
          "proof_delta", "violation_delta", *(m+"_repeat" for m in run.METHODS))


def check_rows(ids, method, records):
    rows = list(records)
    mapped = []
    for r in rows:
        if r["method"] != method:
            raise ValueError("unexpected method")
        if r["reason"] in (LOCAL, COMPACT):
            local = r["reason"] == LOCAL
            if (r["status"] != "PROVED" or method == E or
                    (local and r["phase"] != "location") or
                    (not local and (method != B or r["phase"] != "pairs"))):
                raise ValueError("invalid separator attribution")
            r = dict(r, phase="ice")
        mapped.append(r)
    previous.check_rows(ids, method, mapped)
    return {r["sha256"]: r for r in rows}


def load(root):
    frozen, info, archive, external = gap.cohort()
    refs = {r["sha256"]: r["label"] for r in old.read_table(old.ARCHIVE/"references.csv", old.REFERENCES)}
    profiles = list(map(json.loads, (gap.ARCHIVE/"profile.jsonl").read_text().splitlines()))
    causes = {r["sha256"]: samples.cause(r) for r in profiles[1:]}
    if causes.keys() != frozen.keys() or profiles[0]["solver_sha256"] != run.SOURCE:
        raise ValueError("unexpected historical cohort")
    settings, data = {}, {ARCH: archive}
    for m in run.METHODS:
        cfg = json.loads((root/(m+".json")).read_text())
        expected = dict(method=m, runner_sha256=base.sha(Path(run.__file__)),
                        settings_sha256=base.sha(Path(run.prev.__file__)),
                        worker_sha256=base.sha(Path(bench.__file__)), timer_sha256=base.sha(Path(base.__file__)),
                        timeout_ms=base.LIMIT_MS, address_space=base.LIMIT_AS, upstream=run.chc26.src.REVISION,
                        dev_sha256=run.chc26.PARTITIONS["dev"])
        if not 1 <= cfg["workers"] <= cfg["cpus"] or any(cfg[k] != v for k,v in expected.items()):
            raise ValueError("unexpected runner or limits")
        settings[m] = cfg
        data[m] = check_rows(info, m, old.read_table(root/(m+".csv"), bench.FIELDS))
    shared = [{k: v for k, v in cfg.items() if k not in ("method", "solver_sha256")} for cfg in settings.values()]
    if (any(row != shared[0] for row in shared) or settings[E]["solver_sha256"] != run.SOURCE or
            settings[A]["solver_sha256"] != settings[B]["solver_sha256"]):
        raise ValueError("inconsistent solver sources or settings")
    for h in info:
        votes = {**external[h], **{m: data[m][h] for m in ALL}}
        if old.conflicts(votes, refs[h]):
            raise ValueError("conflicting answers")
        for m in (A, B):
            reason = data[m][h]["reason"]
            if reason in (LOCAL, COMPACT) and (reason == LOCAL) != (info[h]["shape"] == "multi"):
                raise ValueError("wrong separator for input structure")
    remaining = {m: len(native.select_gap(data[m], external)) for m in ALL}
    return settings, info, data, causes, remaining


def targets(data):
    # Keep regressions against the archive even when the fresh baseline missed them.
    return {h for h in data[E] if len({data[m][h]["status"] for m in ALL}) > 1
            or any(data[m][h]["reason"] in (LOCAL, COMPACT) for m in (A,B))}


def diagnose(settings, data):
    ids = targets(data)
    inputs = {h: raw for h,raw in run.chc26.load_dev() if h in ids}
    rows = []
    with ExitStack() as stack:
        packages = {m: stack.enter_context(run.snapshot(m)) for m in run.METHODS}
        for m, p in packages.items():
            if pinned.fingerprint(p) != settings[m]["solver_sha256"]:
                raise ValueError("solver changed after the main trial")

        def job(args):
            h, m = args
            return bench.evaluate((h,inputs[h]), method=m, package=packages[m])

        with ThreadPoolExecutor(min(settings[E]["workers"], WORKERS)) as pool:
            for i in range(TRIALS):
                order = run.METHODS[i:] + run.METHODS[:i]
                print("Paired trial", i+1, len(ids), flush=True)
                jobs = [(h, m) for h in sorted(ids) for m in order]
                rows.extend(dict(row, trial=i+1) for row in pool.map(job, jobs))
    return rows


def validate(data, extra):
    ids = targets(data)
    trials = {(m,h): [] for m in run.METHODS for h in ids}
    if len(extra) != len(ids)*TRIALS*len(run.METHODS):
        raise ValueError("incomplete paired trials")
    for m in run.METHODS:
        for i in range(TRIALS):
            batch = [r for r in extra if r["method"] == m and int(r["trial"]) == i+1]
            for h, row in check_rows(ids, m, batch).items():
                if old.decision(row) and row["status"] not in {data[k][h]["status"] for k in ALL}:
                    raise ValueError("unconfirmed decision on recheck")
                trials[m,h].append(row)
    return trials


def replay(data, extra, workers):
    def tasks():
        for h, raw in run.chc26.load_dev():
            rows = [data[m][h] for m in run.METHODS if old.decision(data[m][h])]
            rows.extend(r for r in extra if r["sha256"] == h and old.decision(r))
            if rows:
                yield h, raw, [(False, r) for r in rows]
    with run.snapshot(E) as package, ProcessPoolExecutor(workers, mp_context=get_context("spawn")) as pool:
        n = sum(size for size, _ in pool.map(partial(previous.replay_one, package=package), tasks()))
    if n != sum(len(solved(data[m])) for m in run.METHODS) + sum(map(old.decision, extra)):
        raise ValueError("incomplete replay")
    print(f"Replayed {n} certificates using frozen {run.COMMIT[:7]}", flush=True)


def stage(row):
    if row["reason"] == LOCAL:
        return "local-or"
    if row["reason"] == COMPACT:
        return "compact"
    return previous.stage(row)


def comparison(info, data, causes, trials):
    for h in sorted(info):
        row = {key: info[h][key] for key in FIELDS[:5]}
        row.update(previous_gap=int(h in causes), cause=causes.get(h, ""))
        for m in ALL:
            r = data[m][h]
            row.update({m: r["status"], m+"_ms": r["elapsed_ms"], m+"_phase": stage(r),
                        m+"_queries": r["queries"], m+"_rounds": r["rounds"]})
        row.update(proof_delta=change(row[E],row[B],"PROVED"),
                   violation_delta=change(row[E],row[B],"VIOLATED"))
        for m in run.METHODS:
            row[m+"_repeat"] = sum(map(old.decision, trials[m,h])) if (m,h) in trials else ""
        yield row


def render(settings, info, data, causes, remaining, trials):
    stats = {m: old.measure(list(data[m].values())) for m in ALL}
    proofs = {m: solved(data[m], "PROVED") for m in ALL}
    bugs = {m: solved(data[m], "VIOLATED") for m in ALL}
    workers = settings[E]["workers"]
    out = ["# CHC-COMP 2026 LIA-Lin 开发集的局部析取与子句重选", "",
           f"相对同批 E，A+B 新增 {len(proofs[B]-proofs[E])} 个证明，丢失 {len(proofs[E]-proofs[B])} 个证明，"
           f"保留 {len(bugs[B]&bugs[E])}/{len(bugs[E])} 个错误检出。"
           f"全量累计时间变化 {(stats[B]['elapsed']/stats[E]['elapsed']-1)*100:+.2f}%。", "",
           "[E 历史归档](../stability/RESULTS.md) · [固定差集](../stable-gap/RESULTS.md) · "
           "[E 同批复跑](stable-or.csv) · [A](local-or.csv) · [A+B](compact-or.csv) · "
           "[805 项对照](comparison.csv) · [补充复测](checks.csv)", "",
           f"冻结 E（stable-or，提交 `{run.COMMIT[:7]}`），按摘要顺序依次运行 E、A、A+B。"
           f"每种方法覆盖相同的 805 项开发输入，每项使用独立进程、匿名输入、10 秒、1 GiB，{workers} 个并行槽。"
           "计时包括进程启动、导入以及原始 Horn 规则上的证书或轨迹验证。最终留出集未运行。", "",
           "- A（local-or）在多关系位置合取搜索失败后，沿用已有正负例、跨位置蕴含以及阶段剩余时间，"
           "按需组合同一位置、不同方向的两个线性界。保留原子单列。图压缩后还原全部位置并重新核验证书。",
           "- A+B（compact-or）保留 A。在单关系最终析取选择中，超过 24 条时继续到最多 96 条。"
           "仅对超限解反向删冗余，仍超过 24 条则尝试从空集重选。允许保留 25 至 96 条的有效候选。"
           "每次删减都保留全部 ICE 约束，候选仍须通过归纳验证。", "",
           "## 全量成绩", "",
           "| 方法 | 证明 | 错误检出 | 合计 | 解决率 | 超时 | 其他未定 | 累计秒 | 均值 ms | PAR-2 ms | 剩余外部证明差集 |",
           "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|"]
    for m in ALL:
        s = stats[m]
        t = s["counts"]["TIMEOUT"]
        out.append(line(NAMES[m], len(proofs[m]), len(bugs[m]), s["solved"], old.rate(s["solved"],len(info)),
                        t, len(info)-s["solved"]-t, f"{s['elapsed']:.2f}", f"{s['mean']:.1f}",
                        f"{s['par2']:.1f}", remaining[m]))
    out += ["", "累计时间为各独立进程耗时之和。PAR-2 对每个未决输入计 20 秒。"
            "外部差集为 Spacer 或 Golem 已证明而该方法未证明的程序数。", "",
            "| 从 | 到 | 保留证明 | 新增证明 | 丢证明 | 保留检出 | 新增检出 | 丢检出 | 总耗时变化 |",
            "|---|---|---:|---:|---:|---:|---:|---:|---:|"]
    for a,b in ((E,A),(E,B),(A,B),(ARCH,E),(ARCH,A),(ARCH,B)):
        out.append(line(NAMES[a], NAMES[b], *delta(data[a],data[b],"PROVED"),
                        *delta(data[a],data[b],"VIOLATED"), f"{(stats[b]['elapsed']/stats[a]['elapsed']-1)*100:+.2f}%"))
    out += ["", "## 同批三种方法共同判定的程序", "",
            "| 集合 | 数量 | 方法 | 累计秒 | 中位 ms | 查询数 | 轮数 |",
            "|---|---:|---|---:|---:|---:|---:|"]
    for label, status in (("全部",None),("证明","PROVED"),("错误检出","VIOLATED")):
        ids = sorted(set.intersection(*(solved(data[m],status) for m in run.METHODS)))
        for m in run.METHODS:
            times = [float(data[m][h]["elapsed_ms"]) for h in ids]
            out.append(line(label,len(ids),NAMES[m], f"{sum(times)/1000:.2f}",
                            f"{median(times):.1f}" if times else "—",
                            *(sum(int(data[m][h][k]) for h in ids) for k in ("queries","rounds"))))
    out += ["", "查询数与迭代轮数使用求解器内部计数，不含独立重放。超时记录无法提供完整计数，"
            "只在三个方法都判定的相同输入上比较。单次计时受并发负载影响。", "",
            "## 预先固定的证明差集", "",
            "| 子集 | 数量 | E 同批证明 | A 证明 | A+B 证明 |",
            "|---|---:|---:|---:|---:|"]
    local = {h for h,c in causes.items() if c == "conflict" and info[h]["shape"] == "multi"}
    greedy = {h for h,c in causes.items() if c == "greedy"}
    if (len(local),len(greedy)) != (19,25):
        raise ValueError("unexpected target cohorts")
    for label, ids in (("原差集",set(causes)),("多关系候选冲突",local),("子句选择触顶",greedy),
                       ("其余差集",set(causes)-local-greedy)):
        out.append(line(label,len(ids),*(len(ids & proofs[m]) for m in run.METHODS)))
    out += ["", "差集及原因沿用历史诊断，在统计前固定。样本可分性不能代替完整证明。", "",
            "## 累计时间变化分解", "",
            "| 对比 E 复跑 | 集合 | 程序数 | E 秒 | 新版秒 | 变化秒 |",
            "|---|---|---:|---:|---:|---:|"]
    before = solved(data[E])
    for m in (A,B):
        after = solved(data[m])
        for label, ids in (("共同判定", before & after), ("新增判定", after-before),
                           ("丢失判定", before-after), ("均未决", info.keys()-(before | after))):
            times = [sum(float(data[k][h]["elapsed_ms"]) for h in sorted(ids))/1000 for k in (E,m)]
            out.append(line(NAMES[m], label, len(ids), *(f"{t:.2f}" for t in times),
                            f"{times[1]-times[0]:+.2f}"))
    out += ["", "## 判定变化与新增搜索路径", "",
            "| 程序 | E 归档 | E 复跑 | A | A+B | A 阶段 | A+B 阶段 | E 复测 | A 复测 | A+B 复测 |",
            "|---|---|---|---|---|---|---|---:|---:|---:|"]
    for h in sorted(targets(data),key=lambda h: info[h]["input"]):
        out.append(line("`"+info[h]["input"]+"`", *(data[m][h]["status"] for m in ALL),
                        *(stage(data[m][h]) or "—" for m in (A,B)),
                        *(f"{sum(map(old.decision,trials[m,h]))}/{TRIALS}" for m in run.METHODS)))
    out += ["", f"所有与 E 归档或同批判定有变化的程序，以及通过新增路径获证的程序，均另跑 {TRIALS} 轮，"
            f"每轮轮换三种方法的启动顺序，最多 {min(workers,WORKERS)} 个并行槽。复测列为判定次数，"
            "不回填主测。local-or 表示进入位置内析取搜索后获证，compact 表示发生过超限重选后获证。"
            "使用某条路径不意味着该证书只能由该路径获得。", "",
            "同批主测和复测的全部证明与错误轨迹另外使用冻结的 E 逐一重放。", ""]
    errors = [(h,m,r) for (m,h), rows in trials.items() for r in rows if r["status"] == "ERROR"]
    if errors:
        out += ["### 补充复测的进程错误", "",
                "以下运行均计为未决，未参与主测统计。", "",
                "| 输入 | 方法 | 轮次 | 原因 |", "|---|---|---:|---|"]
        for h,m,r in sorted(errors, key=lambda item: (item[0],item[1],int(item[2]["trial"]))):
            why = "内存不足" if "out of memory" in r["reason"].lower() else "进程错误，见 checks.csv"
            out.append(line("`"+info[h]["input"]+"`",NAMES[m],r["trial"],why))
        out.append("")
    stable = [h for h in sorted(proofs[B]-proofs[E])
              if not any(map(old.decision,trials[E,h])) and all(map(old.decision,trials[B,h]))]
    out += ["## 复测归因", "",
            f"在 A+B 相对同批 E 的 {len(proofs[B]-proofs[E])} 个新增证明中，"
            f"有 {len(stable)} 个在复测时从 E 的 0/{TRIALS} 提升到 A+B 的 {TRIALS}/{TRIALS}。"
            "仅对变化项和新增路径做了低并发复测，不用该子集估计全体程序的平均速度。", ""]
    for h in sorted(stable, key=lambda k: info[k]["input"]):
        counts = sum(map(old.decision, trials[A,h]))
        out.append(f"- `{info[h]['input']}` 在 A 中为 {counts}/{TRIALS}，"
                   f"A+B 主测阶段为 `{stage(data[B][h])}`。")
    return "\n".join(out)+"\n"


def generated(inputs, extra):
    settings, info, data, causes, remaining = inputs
    trials = validate(data, extra)
    return {"comparison.csv": old.csv_text(FIELDS, comparison(info, data, causes, trials)),
            "RESULTS.md": render(settings, info, data, causes, remaining, trials)}


def manifest(root):
    files = (*RAW, "checks.csv", "comparison.csv", "RESULTS.md")
    return "".join(f"{base.sha(root/name)}  {name}\n" for name in files)


def archive(root, dest, workers):
    if dest.exists() and any(dest.iterdir()):
        raise FileExistsError("choose an empty archive directory")
    inputs = load(root)
    extra = diagnose(inputs[0], inputs[2])
    dest.mkdir(parents=True, exist_ok=True)
    (dest/"checks.csv").write_text(old.csv_text(EXTRA, extra), encoding="utf-8")
    extra = list(old.read_table(dest/"checks.csv", EXTRA))
    replay(inputs[2], extra, workers)
    for name in RAW:
        shutil.copyfile(root/name, dest/name)
    for name, text in generated(inputs, extra).items():
        (dest/name).write_text(text, encoding="utf-8")
    (dest/"SHA256SUMS").write_text(manifest(dest))


def audit(root, workers=0):
    inputs = load(root)
    extra = list(old.read_table(root/"checks.csv", EXTRA))
    files = generated(inputs, extra)
    if (manifest(root) != (root/"SHA256SUMS").read_text()
            or any((root/name).read_text(encoding="utf-8") != v for name, v in files.items())):
        raise ValueError("archive mismatch")
    if workers:
        replay(inputs[2], extra, workers)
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
