"""Audit the dev-only Boolean context and scheduling comparison, including paired repeats."""

from __future__ import annotations

import argparse
import json
import shutil
import sys
import tempfile
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor
from contextlib import ExitStack
from functools import partial
from multiprocessing import get_context
from pathlib import Path
from statistics import median

from . import chc_layers as bench, chc_baseline as base, chc_report as old, pinned
from . import chc_refinement as run, chc_separators_report as prev, chc_native_gap as native
from .chc_layers_report import delta, line, solved
from .chc_guarded_report import change
from .chc_ranked_report import replay_one

AB, C, D = run.METHODS
ARCH = "archived"
ALL = ARCH, AB, C, D
NAMES = {ARCH: "A+B 归档", AB: "A+B 同批", C: "C 多布尔位守卫", D: "C+D 动态预算"}
CONTEXT = "Boolean contexts verified all three conditions"
RAW = tuple(m + suffix for m in run.METHODS for suffix in (".csv", ".json"))
TRIALS = 3
WORKERS = 10
EXTRA = (*bench.FIELDS, "trial", "regions", "context_rounds", "context_ms", "context_stop",
         "context_grant_ms", "context_extra", "location_grant_ms", "location_extra",
         "pair_grant_ms", "pair_extra")
FIELDS = ("sha256", "input", "family", "group", "shape", "archived_gap", "previous_check",
          *(m + suffix for m in ALL for suffix in ("", "_ms", "_phase", "_queries", "_rounds")),
          "proof_delta", "violation_delta", *(m+"_repeat" for m in run.METHODS))


def check_rows(ids, method, records):
    """Apply the historical timer, phase and certificate checks to every profile."""
    mapped, rows = [], list(records)
    for r in rows:
        if r["method"] != method:
            raise ValueError("unexpected method")
        if r["reason"] == CONTEXT:
            if r["status"] != "PROVED" or r["phase"] != "pairs" or method == AB:
                raise ValueError("invalid context attribution")
            r = dict(r, phase="ice")
        mapped.append(dict(r,method=AB))
    prev.check_rows(ids, AB, mapped)
    return {r["sha256"]: r for r in rows}


def load(root):
    prior, info, before, _, _ = prev.load(prev.run.ARCHIVE)
    if prior[AB]["solver_sha256"] != run.SOURCE:
        raise ValueError("wrong baseline snapshot")
    _, _, external = old.load(old.ARCHIVE)
    frozen_gap = native.select_gap(before[AB], external)
    previous = prev.targets(before)
    if len(frozen_gap) != 83 or len(previous) != 6:
        raise ValueError("historical cohorts changed")
    refs = {r["sha256"]: r["label"] for r in old.read_table(old.ARCHIVE/"references.csv", old.REFERENCES)}
    settings, data = {}, {ARCH: before[AB]}
    for m in run.METHODS:
        cfg = json.loads((root/(m+".json")).read_text())
        expected = dict(method=m, runner_sha256=base.sha(Path(run.__file__)),
                        settings_sha256=base.sha(Path(run.prev.__file__)),
                        worker_sha256=base.sha(Path(bench.__file__)), timer_sha256=base.sha(Path(base.__file__)),
                        timeout_ms=base.LIMIT_MS, address_space=base.LIMIT_AS, upstream=run.chc26.src.REVISION,
                        dev_sha256=run.chc26.PARTITIONS["dev"], z3_sha256=prior[AB]["z3_sha256"])
        if not 1 <= cfg["workers"] <= cfg["cpus"] or any(cfg[k] != v for k,v in expected.items()):
            raise ValueError("unexpected runner or limits")
        settings[m] = cfg
        data[m] = check_rows(info, m, old.read_table(root/(m+".csv"), bench.FIELDS))
    shared = [{k: v for k, v in cfg.items() if k not in ("method", "solver_sha256")} for cfg in settings.values()]
    if (any(row != shared[0] for row in shared) or settings[AB]["solver_sha256"] != run.SOURCE or
            settings[C]["solver_sha256"] != settings[D]["solver_sha256"]):
        raise ValueError("inconsistent solver sources or settings")
    for h in info:
        votes = {**external[h], **{m: data[m][h] for m in ALL}}
        if old.conflicts(votes, refs[h]):
            raise ValueError("conflicting answers")
        for m in run.METHODS:
            if data[m][h]["reason"] == CONTEXT and info[h]["shape"] != "mixed":
                raise ValueError("context proof on nonmixed input")
    remaining = {m: len(native.select_gap(data[m], external)) for m in ALL}
    return settings, info, data, previous, frozen_gap, remaining


def targets(data, previous):
    return set(previous) | {h for h in data[AB]
                            if len({data[m][h]["status"] for m in ALL}) > 1}


# The primary 805 runs use the shared, unmodified worker. On repeats only,
# request two more fields from the returned answer. No solver hooks or input IDs.
PROBE = """
from pathlib import Path
import json, sys
package, root, path = map(Path, sys.argv[1:4])
sys.path[:0] = [str(package.parent), str(root)]
from evaluation import chc_layers
chc_layers.FIELDS += ("pair_stats","location_stats")
print(json.dumps(chc_layers.worker(sys.argv[4], package, path, int(sys.argv[5]))))
"""


def repeat(item, *, packages):
    h, raw, method = item
    pkg = packages[method]
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp)/"input.smt2"
        path.write_bytes(raw)
        cmd = ["prlimit", "--core=0", f"--as={base.LIMIT_AS}", "--", sys.executable,
               "-I", "-B", "-c", PROBE, pkg, bench.ROOT, path, method, str(base.LIMIT_MS)]
        row = base.measure(cmd, "quadratic", path.parent)
    row["method"] = method
    row["reason"] = row["reason"].replace(str(pkg.parent), "<snapshot>").replace(str(bench.ROOT), "<project>")
    pair = row.pop("pair_stats", {})
    location = row.pop("location_stats", {})
    ctx = pair.get("contexts", {})
    if ctx:
        row.update(regions=ctx.get("regions",0), context_rounds=ctx["rounds"],
                   context_ms=ctx["elapsed_ms"], context_stop=ctx["stop"])
    for prefix, stats in (("context",ctx), ("location",location), ("pair",pair)):
        if stats:
            row[prefix+"_grant_ms"] = stats.get("grant_ms",0)
            row[prefix+"_extra"] = stats.get("extra_rounds",0)
    return dict(sha256=h, **row)


def diagnose(settings, data, previous):
    ids = targets(data,previous)
    inputs = {h: raw for h,raw in run.chc26.load_dev() if h in ids}
    rows = []
    with ExitStack() as stack:
        packages = {m: stack.enter_context(run.snapshot(m)) for m in run.METHODS}
        for m, p in packages.items():
            if pinned.fingerprint(p) != settings[m]["solver_sha256"]:
                raise ValueError("solver changed after the main trial")
        with ThreadPoolExecutor(min(settings[AB]["workers"], WORKERS)) as pool:
            for i in range(TRIALS):
                order = run.METHODS[i:] + run.METHODS[:i]
                print("Paired trial", i+1, len(ids), flush=True)
                jobs = [(h, inputs[h], m) for h in sorted(ids) for m in order]
                rows.extend(dict(row, trial=i+1) for row in pool.map(partial(repeat, packages=packages), jobs))
    return rows


def extended(row):
    return any(float(row[k] or 0) > 0 for k in EXTRA if k.endswith(("_grant_ms","_extra")))


def validate(data, previous, extra):
    ids = targets(data,previous)
    trials = {(m,h): [] for m in run.METHODS for h in ids}
    if len(extra) != len(ids)*TRIALS*len(run.METHODS):
        raise ValueError("incomplete paired trials")
    for m in run.METHODS:
        for i in range(TRIALS):
            batch = [r for r in extra if r["method"] == m and int(r["trial"]) == i+1]
            for h, row in check_rows(ids, m, batch).items():
                expected = {data[k][h]["status"] for k in ALL} & set(old.DECISIONS)
                if old.decision(row) and expected and row["status"] not in expected:
                    raise ValueError("conflicting decision on recheck")
                if m != D and extended(row):
                    raise ValueError("grant in fixed profile")
                if row["reason"] == CONTEXT and (not row["context_rounds"] or row["context_stop"] != "proved"):
                    raise ValueError("missing context metadata")
                trials[m,h].append(row)
    for h in ids:
        decisions = {row["status"] for m in run.METHODS for row in trials[m,h] if old.decision(row)}
        if len(decisions) > 1:
            raise ValueError("conflicting repeat outcomes")
    return trials


def replay(data, extra, workers):
    def tasks():
        for h, raw in run.chc26.load_dev():
            rows = [data[m][h] for m in run.METHODS if old.decision(data[m][h])]
            rows.extend(r for r in extra if r["sha256"] == h and old.decision(r))
            if rows:
                yield h, raw, [(False, r) for r in rows]
    with run.snapshot(AB) as package, ProcessPoolExecutor(workers, mp_context=get_context("spawn")) as pool:
        n = sum(size for size, _ in pool.map(partial(replay_one, package=package), tasks()))
    if n != sum(len(solved(data[m])) for m in run.METHODS) + sum(map(old.decision, extra)):
        raise ValueError("incomplete replay")
    print(f"Replayed {n} certificates using frozen {run.COMMIT[:7]}", flush=True)


def stage(row):
    return "contexts" if row["reason"] == CONTEXT else prev.stage(row)


def comparison(info, data, previous, frozen_gap, trials):
    for h in sorted(info):
        row = {key: info[h][key] for key in FIELDS[:5]}
        row.update(archived_gap=int(h in frozen_gap), previous_check=int(h in previous))
        for m in ALL:
            r = data[m][h]
            row.update({m: r["status"], m+"_ms": r["elapsed_ms"], m+"_phase": stage(r),
                        m+"_queries": r["queries"], m+"_rounds": r["rounds"]})
        row.update(proof_delta=change(row[AB],row[D],"PROVED"),
                   violation_delta=change(row[AB],row[D],"VIOLATED"))
        for m in run.METHODS:
            row[m+"_repeat"] = sum(map(old.decision, trials[m,h])) if (m,h) in trials else ""
        yield row


def render(settings, info, data, previous, frozen_gap, remaining, trials):
    stats = {m: old.measure(list(data[m].values())) for m in ALL}
    proofs = {m: solved(data[m], "PROVED") for m in ALL}
    bugs = {m: solved(data[m], "VIOLATED") for m in ALL}
    workers = settings[AB]["workers"]
    out = ["# CHC-COMP 2026 LIA-Lin 开发集的多布尔位守卫与动态预算", "",
           f"相对同批 A+B，C+D 新增 {len(proofs[D]-proofs[AB])} 个证明，丢失 {len(proofs[AB]-proofs[D])} 个证明，"
           f"保留 {len(bugs[D]&bugs[AB])}/{len(bugs[AB])} 个错误检出。"
           f"全量累计时间变化 {(stats[D]['elapsed']/stats[AB]['elapsed']-1)*100:+.2f}%。", "",
           "[上轮 A+B](../separators/RESULTS.md) · [同批 A+B](compact-or.csv) · [C](multiguard-or.csv) · "
           "[C+D](progress-or.csv) · [逐项对照](comparison.csv) · [配对复测](checks.csv)", "",
           f"冻结提交 `{run.COMMIT[:7]}`。按输入摘要排序，依次运行 A+B、C、C+D，每组 805 项。"
           f"每项独立进程，10 秒、1 GiB、{workers} 个并行槽。用匿名输入，计入进程启动、导入和原始规则核验。"
           "未运行最终留出集。", "",
           "- C 保留 A+B。在单关系守卫方向搜索失败后，根据 ICE 样本激活布尔组合，"
           "用有限阈值上的区间和差分约束表示每组状态。试探上限 192 轮、1.35 秒且不超过当前阶段余量的 36%。"
           "若不收敛，沿用原始反例历史继续搜索。",
           "- C+D 检查最近八轮的不同样本和单轮耗时。至少六个首次出现的样本时，"
           "允许在原总预算内追加轮数和时间。位置与单关系追加阶段最多各借用 1.8 秒，"
           "借用时给后续阶段留下至少 1.25 秒。内部布尔分组只使用单关系阶段的时间。"
           "到期、冲突、无法生成候选时不追加。", "",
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
    for a,b in ((AB,C),(AB,D),(C,D),(ARCH,AB),(ARCH,C),(ARCH,D)):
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
            "| 子集 | 数量 | A+B 同批证明 | C 证明 | C+D 证明 |",
            "|---|---:|---:|---:|---:|"]
    for label, ids in [("全部",set(frozen_gap))] + [
        (label,{h for h in frozen_gap if info[h]["shape"] == shape})
        for label,shape in (("单关系布尔混合","mixed"),("多关系","multi"),("单关系纯整数","integer"))]:
        out.append(line(label,len(ids),*(len(ids & proofs[m]) for m in run.METHODS)))
    out += ["", "固定上轮 A+B 与外部基线的 83 个差集程序。各版本全量差集另行计算，包含新出现的漏证。", "",
            "## 累计时间变化分解", "",
            "| 对比 A+B 同批 | 集合 | 程序数 | A+B 秒 | 新版秒 | 变化秒 |",
            "|---|---|---:|---:|---:|---:|"]
    before = solved(data[AB])
    for m in (C,D):
        after = solved(data[m])
        for label, ids in (("共同判定", before & after), ("新增判定", after-before),
                           ("丢失判定", before-after), ("均未决", info.keys()-(before | after))):
            times = [sum(float(data[k][h]["elapsed_ms"]) for h in sorted(ids))/1000 for k in (AB,m)]
            out.append(line(NAMES[m], label, len(ids), *(f"{t:.2f}" for t in times),
                            f"{times[1]-times[0]:+.2f}"))
    ids = targets(data, previous)
    out += ["", "## 稳定性与归因", "",
            f"上轮六项及本轮相对归档或同批发生状态变化的程序合并为 {len(ids)} 项。"
            f"每项另跑 {TRIALS} 轮，每轮轮换三种配置的启动顺序，最多 {min(workers,WORKERS)} 个并行槽。"
            "复测保留主测的时间、内存与独立验证约束。主测不被复测覆盖。"
            "该子集偏向困难和易波动的程序，不能外推为全体程序的稳定率。", "",
            "| 方法 | 每次均判定 | 判定波动 | 每次均未决 | 成功次数 | 总次数 | 复测进程错误 |",
            "|---|---:|---:|---:|---:|---:|---:|"]
    counts = {(m,h): sum(map(old.decision,rows)) for (m,h),rows in trials.items()}
    for m in run.METHODS:
        n = [counts[m,h] for h in ids]
        errors = sum(r["status"]=="ERROR" for h in ids for r in trials[m,h])
        out.append(line(NAMES[m], n.count(TRIALS), sum(0 < x < TRIALS for x in n),
                        n.count(0), sum(n), len(ids)*TRIALS, errors))
    out += ["", "| 对照 | 主测新增证明 | 其中直接通过布尔分组 | 新增中从 0/3 到 3/3 | 主测丢证明 | 丢失中从 3/3 到 0/3 |",
            "|---|---:|---:|---:|---:|---:|"]
    for a,b in ((AB,C),(AB,D),(C,D)):
        gains,losses = proofs[b]-proofs[a], proofs[a]-proofs[b]
        out.append(line(NAMES[a]+" → "+NAMES[b],len(gains),sum(data[b][h]["reason"] == CONTEXT for h in gains),
                        sum(counts[a,h]==0 and counts[b,h]==TRIALS for h in gains),len(losses),
                        sum(counts[a,h]==TRIALS and counts[b,h]==0 for h in losses)))
    extra = [r for h in ids for r in trials[D,h] if extended(r)]
    out += ["", f"在 C+D 的补充复测中，{len(extra)} 次返回记录报告了额外时间或轮数，"
            f"其中 {sum(map(old.decision,extra))} 次得到判定。超时被终止的进程可能没有返回阶段记录。"
            "获得额外预算不代表结论依赖它，判断增益还需结合与 C 配对的复测。", "",
            "## 逐项判定和复测", "",
            "| 程序 | 上轮 | A+B | C | C+D | C 阶段 | C+D 阶段 | A+B 复测 | C 复测 | C+D 复测 | 调度追加次数 |",
            "|---|---|---|---|---|---|---|---:|---:|---:|---:|"]
    for h in sorted(ids,key=lambda h: info[h]["input"]):
        out.append(line("`"+info[h]["input"]+"`", *(data[m][h]["status"] for m in ALL),
                        *(stage(data[m][h]) or "—" for m in (C,D)),
                        *(f"{counts[m,h]}/{TRIALS}" for m in run.METHODS),
                        sum(map(extended,trials[D,h]))))
    out += ["", "contexts 为多布尔位守卫，masks 和 local-or 为多关系位置搜索，compact 为子句重选。"
            "复测次数统计得到有效证明或经验证的错误轨迹的次数。所有主测与复测判定均使用冻结 A+B 再次重放。"]
    errors = [(h,m,r) for (m,h), rows in trials.items() for r in rows if r["status"] == "ERROR"]
    if errors:
        out += ["", "### 补充复测的进程错误", "", "以下运行计为未决。", "",
                "| 输入 | 方法 | 轮次 | 原因 |", "|---|---|---:|---|"]
        for h,m,r in sorted(errors,key=lambda item:(item[0],item[1],int(item[2]["trial"]))):
            why = "内存不足" if "out of memory" in r["reason"].lower() else "进程错误，见 checks.csv"
            out.append(line("`"+info[h]["input"]+"`",NAMES[m],r["trial"],why))
    return "\n".join(out)+"\n"


def generated(inputs, extra):
    settings, info, data, previous, frozen_gap, remaining = inputs
    trials = validate(data, previous, extra)
    return {"comparison.csv": old.csv_text(FIELDS, comparison(info, data, previous, frozen_gap, trials)),
            "RESULTS.md": render(*inputs, trials)}


def manifest(root):
    files = (*RAW, "checks.csv", "comparison.csv", "RESULTS.md")
    return "".join(f"{base.sha(root/name)}  {name}\n" for name in files)


def archive(root, dest, workers):
    if dest.exists() and any(dest.iterdir()):
        raise FileExistsError("choose an empty archive directory")
    inputs = load(root)
    extra = diagnose(inputs[0], inputs[2], inputs[3])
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
