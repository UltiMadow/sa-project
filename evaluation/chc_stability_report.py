"""Paired stability study, supplementary phase timings and frozen CHC replay."""

from __future__ import annotations

import argparse
import json
import shutil
import sys
import tempfile
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor
from functools import partial
from contextlib import ExitStack
from multiprocessing import get_context
from pathlib import Path
from statistics import median

from . import chc_baseline as base, chc_ranked_report as prev, chc_layers as bench
from . import chc_stability as run, chc_report as old, pinned
from .chc_layers_report import delta, line, solved

D, E = run.METHODS
ARCH = "archived"
ALL = (ARCH, D, E)
NAMES = {ARCH: "D 归档", D: "D 复跑", E: "E 稳定调度"}
RAW = tuple(m + suffix for m in run.METHODS for suffix in (".csv", ".json"))
TRIALS = 5
WORKERS = 6
PILOT = run.ARCHIVE.with_name("stability-128")
FIXED = "b60e150577d3b17627a9ca68600de6d8eb5e96c9992ee80255a6f979b7c8f155"
EXTRA = (*bench.FIELDS, "trial", "stage", "phase_ms", "stage_queries", "stage_rounds",
         "stop", "cert_allowance_ms", "cert_ms", "cert_error")
FIELDS = ("sha256", "input", "family", "group", "shape", "prior_gap", "lost_entry", "target",
          *(m + suffix for m in ALL for suffix in ("", "_ms", "_phase", "_queries", "_rounds")),
          "proof_delta", "violation_delta", "D_recovered", "E_recovered")


def targets(previous):
    """Freeze the three B -> D losses from the previous paired run."""
    return solved(previous[prev.B], "PROVED") - solved(previous[D], "PROVED")


def subset(data, focus):
    regressions = (solved(data[ARCH]) | solved(data.get("fixed", {}))) - solved(data[E])
    return focus | regressions | (solved(data[D]) ^ solved(data[E]))


def load(root):
    prior, info, archived = prev.load(prev.run.ARCHIVE)
    if prior[D]["solver_sha256"] != run.SOURCE:
        raise ValueError("reference changed")
    _, _, external = old.load(old.ARCHIVE)
    refs = {r["sha256"]: r["label"] for r in old.read_table(old.ARCHIVE/"references.csv", old.REFERENCES)}
    settings, data = {}, {ARCH: archived[D]}
    for m in run.METHODS:
        cfg = json.loads((root / (m+".json")).read_text())
        expected = dict(method=m, runner_sha256=base.sha(Path(run.__file__)),
                        settings_sha256=base.sha(Path(run.prev.__file__)),
                        worker_sha256=base.sha(Path(bench.__file__)), timer_sha256=base.sha(Path(base.__file__)),
                        timeout_ms=base.LIMIT_MS, address_space=base.LIMIT_AS, upstream=run.chc26.src.REVISION,
                        dev_sha256=run.chc26.PARTITIONS["dev"], z3_sha256=prior[D]["z3_sha256"])
        if not 1 <= cfg["workers"] <= cfg["cpus"] or any(cfg[k] != v for k, v in expected.items()):
            raise ValueError("unexpected runner, solver or limits")
        settings[m] = cfg
        data[m] = prev.check_rows(info, m, old.read_table(root/(m+".csv"), bench.FIELDS))
    shared = [{k: v for k, v in cfg.items() if k not in ("method", "solver_sha256")} for cfg in settings.values()]
    if shared[0] != shared[1] or settings[D]["solver_sha256"] != run.SOURCE:
        raise ValueError("inconsistent solver snapshots or settings")
    for h in info:
        votes = {**external[h], **{m: data[m][h] for m in ALL}}
        if old.conflicts(votes, refs[h]):
            raise ValueError(f"direction conflict on {h}")
    if settings[E]["solver_sha256"] != FIXED:
        data["fixed"] = prev.check_rows(info, E, old.read_table(PILOT/(E+".csv"), bench.FIELDS))
    focus = targets(archived)
    if len(focus) != 3:
        raise ValueError("historical cohort changed")
    return settings, info, data, focus


# Only the supplemental children write telemetry. The two primary runs use
# the unmodified common worker and identical external limits.
PROBE = """
from pathlib import Path
import json, sys
from time import monotonic
folder, root, path = map(Path, sys.argv[1:4])
sys.path[:0] = [str(folder.parent), str(root)]
from evaluation import chc_layers
from loopinv import locations, disjunctions
events = {}
def emit(**values):
    events.update(values)
    Path("phase.json").write_text(json.dumps(events))
original = locations.Graph.certificate
def record(self, inv, budget, **kwargs):
    start = monotonic()
    error = ""
    try:
        return original(self, inv, budget, **kwargs)
    except Exception as exc:
        error = str(exc)[:100]
        raise
    finally:
        emit(cert_allowance_ms=round((budget.deadline-start)*1000, 3),
             cert_ms=round((monotonic()-start)*1000, 3), cert_error=error)
locations.Graph.certificate = record
def wrap(fn, stage):
    def measured(*args, **kwargs):
        result = fn(*args, **kwargs)
        stats = result[1]
        if stats:
            emit(stage=stage, phase_ms=stats['elapsed_ms'], stage_queries=stats['queries'],
                 stage_rounds=stats.get('rounds',stats.get('backward_rounds',0)+stats.get('mask_rounds',0)),
                 stop=stats['stop'])
        return result
    return measured
locations.attempt = wrap(locations.attempt, "location")
disjunctions.attempt = wrap(disjunctions.attempt, "pairs")
print(json.dumps(chc_layers.worker(sys.argv[4], folder, path, int(sys.argv[5]))))
"""


def probe(job, *, packages):
    h, raw, method, trial = job
    package = packages[method]
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp)/"input.smt2"
        path.write_bytes(raw)
        cmd = ["prlimit", "--core=0", f"--as={base.LIMIT_AS}", "--", sys.executable, "-I", "-B",
               "-c", PROBE, str(package), str(bench.ROOT), str(path), method, str(base.LIMIT_MS)]
        row = base.measure(cmd, "quadratic", path.parent)
        meta = Path(tmp)/"phase.json"
        if meta.exists() and meta.stat().st_size:
            row.update(json.loads(meta.read_text()))
    row["method"] = method
    row["reason"] = row["reason"].replace(str(package.parent), "<snapshot>").replace(str(bench.ROOT), "<project>")
    return dict(sha256=h, trial=trial, **row)


def diagnose(settings, data, focus):
    ids = subset(data, focus)
    inputs = {h: raw for h, raw in run.chc26.load_dev() if h in ids}
    rows = []
    with ExitStack() as stack:
        packages = {m: stack.enter_context(run.snapshot(m)) for m in run.METHODS}
        for m, package in packages.items():
            if pinned.fingerprint(package) != settings[m]["solver_sha256"]:
                raise ValueError("solver changed during the study")
        workers = min(settings[D]["workers"], WORKERS)
        with ThreadPoolExecutor(workers) as pool:
            for t in range(1, TRIALS+1):
                order = (D, E) if t % 2 else (E, D)
                jobs = [(h, inputs[h], m, t) for h in sorted(ids) for m in order]
                print("Paired checks", t, len(jobs), flush=True)
                rows.extend(pool.map(partial(probe, packages=packages), jobs))
    return rows


def replay(data, extra, workers):
    def tasks():
        for h, raw in run.chc26.load_dev():
            rows = [data[m][h] for m in run.METHODS if old.decision(data[m][h])]
            rows.extend(r for r in extra if r["sha256"] == h and old.decision(r))
            if rows:
                # Reuse the frozen reader without requesting clause deletions.
                yield h, raw, [(False, r) for r in rows]
    with run.snapshot(D) as package, ProcessPoolExecutor(workers, mp_context=get_context("spawn")) as pool:
        n = sum(size for size, _ in pool.map(partial(prev.replay_one, package=package), tasks()))
    if n != sum(len(solved(data[m])) for m in run.METHODS) + sum(map(old.decision, extra)):
        raise ValueError("incomplete replay")
    print(f"Replayed {n} certificates using frozen {run.COMMIT[:7]}", flush=True)


def validate(data, focus, extra):
    ids = subset(data, focus)
    for t in range(1, TRIALS+1):
        for m in run.METHODS:
            batch = [r for r in extra if r["method"] == m and int(r["trial"]) == t]
            prev.check_rows(ids, m, batch)
    if len(extra) != TRIALS * len(ids) * len(run.METHODS):
        raise ValueError("unexpected number of trials")
    for r in extra:
        h = r["sha256"]
        if old.decision(r) and r["status"] not in {data[m][h]["status"] for m in data} | (
                {"PROVED"} if h in focus else set()):
            raise ValueError("conflicting recheck")
        if r["stage"] not in ("", "location", "pairs"):
            raise ValueError("unknown stage")
    return {(m, h): [r for r in extra if r["method"] == m and r["sha256"] == h]
            for h in ids for m in run.METHODS}


def comparison(info, data, focus, trials):
    from .chc_guarded_report import change
    for h in sorted(info):
        row = dict(info[h], target=int(h in focus))
        for m in ALL:
            r = data[m][h]
            row.update({m: r["status"], m+"_ms": r["elapsed_ms"], m+"_phase": prev.stage(r),
                        m+"_queries": r["queries"], m+"_rounds": r["rounds"]})
        row.update(proof_delta=change(row[D], row[E], "PROVED"),
                   violation_delta=change(row[D], row[E], "VIOLATED"))
        for m, field in ((D, "D_recovered"), (E, "E_recovered")):
            row[field] = sum(map(old.decision, trials[m,h])) if (m,h) in trials else ""
        yield row


def render(settings, info, data, focus, trials):
    stats = {m: old.measure(list(data[m].values())) for m in ALL}
    proofs = {m: solved(data[m], "PROVED") for m in ALL}
    bugs = {m: solved(data[m], "VIOLATED") for m in ALL}
    ids = subset(data, focus)
    workers = settings[D]["workers"]
    out = ["# CHC-COMP 2026 LIA-Lin 开发集的证明稳定性与预算分配", "",
           f"固定上一轮 B 已证明而 D 丢失的三个输入。E 本轮恢复 {len(proofs[E]&focus)}/3，"
           f"同批冻结 D 自行恢复 {len(proofs[D]&focus)}/3。"
           f"全开发集相对同批 D 新增 {len(proofs[E]-proofs[D])} 个证明、丢失 {len(proofs[D]-proofs[E])} 个，"
           f"保留 {len(bugs[E]&bugs[D])}/{len(bugs[D])} 个错误检出。", "",
           "[上一轮 D](../ranked/RESULTS.md) · [同批 D](ranked-or.csv) · [E](stable-or.csv) · "
           "[逐项对照](comparison.csv) · [复测与阶段计时](checks.csv)", "",
           f"D 从提交 `{run.COMMIT[:7]}` 提取，E 使用新的 `stable-or` 模式。两轮按摘要顺序各跑 805 项，"
           f"每项一个匿名输入、独立进程、10 秒、1 GiB，{workers} 个并行槽。"
           "两个配置均需在总时限内重放原始 Horn 规则。开发集结果用于调试和对比，最终留出集未运行。", "",
           "## 固定回退样本与原因", "",
           "- HOLA/13.c 的压缩图能找到归纳候选。还原中间位置时，量词消去有时生成 "
           "`0 == (1 + x6) % 2` 一类的同余关系。原来的线性打印器会拒绝此类公式。"
           "E 将合法的常数模数、常数余数等式转为验证器支持的形式，仍独立检查所有规则。",
           "- HOLA/45.c 有 61 个关系、76 条规则。D 给图压缩、逆向传播和证书恢复合计最多 1.5 秒。"
           "E 保留 1.5 秒的候选搜索上限，得到候选后允许证书恢复及验证使用同一位置搜索预算的余量。"
           "该预算仍为剩余时间的三分之二且最多 4 秒。原始超时记录没有阶段明细，无法逐项认定超时发生在哪一步。",
           "- durationThm 属于单关系守卫搜索。原始获证记录需要数百轮。E 在原有 5.5 秒且最多剩余时间 70% 的上限内，"
           "为各候选层增量维护可用集合，复用三个独立的 SMT 求解器。每个假设在单独的压栈作用域内验证。", "",
           "| 程序 | D 归档 | D 复跑 | E | D 复跑秒 | E 秒 | D 复测获证 | E 复测获证 |",
           "|---|---|---|---|---:|---:|---:|---:|"]

    def name(h):
        return "`"+info[h]["input"]+"`"

    def rate(m, h):
        return f"{sum(r['status']=='PROVED' for r in trials[m,h])}/{TRIALS}"

    for h in sorted(focus):
        out.append(line(name(h), *(data[m][h]["status"] for m in ALL),
                        *(f"{float(data[m][h]['elapsed_ms'])/1000:.2f}" for m in (D,E)), rate(D,h),rate(E,h)))
    prior = "归档 D 或固定轮数版的回退" if "fixed" in data else "归档 D 的回退"
    out += ["", f"补充实验对三个目标、同批判定变化及相对{prior}分别跑 {TRIALS} 次，"
            f"每轮交替两种方法的启动顺序，最多 {min(WORKERS, workers)} 个并行槽。"
            "预算与主测相同。补充测量记录阶段计时，纳入超时，保留原始主测结果。", "",
            "| 目标 | 方法 | 获证 | 中位秒 | 最慢秒 | 阶段中位 ms | 阶段轮数中位 | 证书可用中位 ms | 证书中位 ms | 证书异常次数 | 含取模证书数 |",
            "|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|"]
    for h in sorted(focus):
        for m in (D, E):
            rows = trials[m,h]
            def mid(field):
                values = [float(r[field]) for r in rows if r[field]]
                return f"{median(values):.1f}" if values else "—"
            seconds = [float(r["elapsed_ms"])/1000 for r in rows]
            out.append(line(name(h), NAMES[m], rate(m,h), f"{median(seconds):.2f}", f"{max(seconds):.2f}",
                            mid("phase_ms"), mid("stage_rounds"), mid("cert_allowance_ms"), mid("cert_ms"),
                            sum(bool(r["cert_error"]) for r in rows), sum("%" in r["certificate"] for r in rows)))
    out += ["", "阶段指位置搜索或单关系追加搜索，证书计时指位置恢复与三个验证条件检查。阶段中位数只统计实际记录到的值。"
            "进程超时前没有返回的阶段会留空。诊断额外记录了阶段开销，复测与主测并行度不同。", "",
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
    for a, b in ((ARCH, D), (ARCH, E), (D, E)):
        out.append(line(f"{NAMES[a]} → {NAMES[b]}", *delta(data[a], data[b], "PROVED"),
                        *delta(data[a], data[b], "VIOLATED"), f"{stats[b]['elapsed']/stats[a]['elapsed']-1:+.2%}"))

    out += ["", "## 固定成功集合的开销", "",
            "| 判定 | 方法 | 项数 | 累计秒 | 中位 ms | 导入累计秒 | 搜索查询数 |",
            "|---|---|---:|---:|---:|---:|---:|"]
    for label, group in (("共同证明", proofs[D]&proofs[E]), ("共同检出", bugs[D]&bugs[E])):
        for m in (D, E):
            rows = [data[m][h] for h in sorted(group)]
            times = [float(r["elapsed_ms"]) for r in rows]
            out.append(line(label, NAMES[m], len(rows), f"{sum(times)/1000:.2f}", f"{median(times):.1f}",
                            f"{sum(float(r['import_ms']) for r in rows)/1000:.2f}", sum(int(r["queries"]) for r in rows)))
    out += ["", "查询统计只包含成功返回时报告的显式搜索检查。导入和重放耗时计入端到端时间。"
            "完整开发集每种方法各一轮，小幅耗时差异可能受机器负载和调度影响。", "",
            "## 分组证明覆盖", "",
            "| 程序组 | 项数 | D 归档 | D 复跑 | E | 相对复跑新增 | 丢失 |",
            "|---|---:|---:|---:|---:|---:|---:|"]
    groups = [("多关系", "multi"), ("单关系纯整数", "integer"), ("单关系含布尔", "mixed")]
    for label, shape in groups:
        group = {h for h in info if info[h]["shape"] == shape}
        out.append(line(label, len(group), *(len(proofs[m]&group) for m in ALL),
                        len((proofs[E]-proofs[D])&group), len((proofs[D]-proofs[E])&group)))
    family = {r["sha256"] for r in old.read_table(prev.run.ARCHIVE/"comparison.csv", prev.FIELDS)
              if r["target"] == "1"}
    if len(family) != 35 or not family <= set(info):
        raise ValueError("previous cohort changed")
    out.append(line("上一轮 DRAGON 与 FIREFLY 目标", len(family), *(len(proofs[m]&family) for m in ALL),
                    len((proofs[E]-proofs[D])&family), len((proofs[D]-proofs[E])&family)))
    out += ["", "最后一行是单关系含布尔组的子集。", "",
            "## 逐项变化与复测", "",
            "| 程序 | D 归档 | D 复跑 | E | D 阶段 | E 阶段 | D 复测判定 | E 复测判定 |",
            "|---|---|---|---|---|---|---:|---:|"]
    for h in sorted(info, key=name):
        if h not in ids and len({data[m][h]["status"] for m in ALL}) == 1:
            continue
        counts = [f"{sum(map(old.decision, trials[m,h]))}/{TRIALS}" if h in ids else "—" for m in (D,E)]
        out.append(line(name(h), *(data[m][h]["status"] for m in ALL),
                        *(prev.stage(data[m][h]) or "—" for m in (D,E)), *counts))
    if settings[E]["solver_sha256"] != FIXED:
        out.extend(round_comparison(info, data, trials))
    out += ["", "所有判定由冻结 D 再次独立重放，超时和资源耗尽均计为未判定。", ""]
    return "\n".join(out)


def round_comparison(info, data, trials):
    """Keep the original wall clock and report the fixed-cap trial separately."""
    if manifest(PILOT) != (PILOT/"SHA256SUMS").read_text():
        raise ValueError("fixed-cap archive changed")
    if json.loads((PILOT/(E+".json")).read_text())["solver_sha256"] != FIXED:
        raise ValueError("wrong fixed-cap snapshot")
    fixed = data["fixed"]
    fixed_trials = list(old.read_table(PILOT/"checks.csv", EXTRA))
    before, after = solved(fixed, "PROVED"), solved(data[E], "PROVED")
    out = ["", "## 位置搜索的轮数与剩余时间", "",
           "[首版优化](../stability-128/RESULTS.md)保留 128 轮上限。检查首版相对 D 归档的回退时，"
           "发现位置掩码搜索可能在时间尚有余量时用尽轮数。最终版达到 128 轮后，若仍能生成候选，"
           "且剩余时间超过此前每轮平均耗时加 100 ms，则继续至多 64 轮。位置搜索总时限和外部上限均不变。",
           "", "两版都跑了同一开发集，复用同一批冻结 D 数据。首版的回退参与了改进设计，"
           "这组试验用于开发诊断。其余输入的变化也可能来自运行时间波动。", "",
           "| 优化配置 | 证明 | 错误检出 | 累计秒 |",
           "|---|---:|---:|---:|"]
    for label, results in (("固定 128 轮", fixed), ("按余量追加", data[E])):
        stats = old.measure(list(results.values()))
        out.append(line(label, len(solved(results,"PROVED")), len(solved(results,"VIOLATED")),
                        f"{stats['elapsed']:.2f}"))
    out += ["", f"按余量追加相对固定轮数新增 {len(after-before)} 个证明，丢失 {len(before-after)} 个。",
            "", "| 潜在回退或变化 | 固定 128 轮 | 按余量追加 | 固定复测获证 | 追加复测获证 |",
            "|---|---|---|---:|---:|"]
    changed = (before ^ after) | (solved(data[ARCH], "PROVED") - before)

    def rate(rows):
        return f"{sum(r['status']=='PROVED' for r in rows)}/{len(rows)}" if rows else "—"

    for h in sorted(changed):
        first = [r for r in fixed_trials if r["sha256"] == h and r["method"] == E]
        out.append(line("`"+info[h]["input"]+"`", fixed[h]["status"], data[E][h]["status"],
                        rate(first), rate(trials.get((E,h), []))))
    return out


def generated(inputs, extra):
    settings, info, data, focus = inputs
    trials = validate(data, focus, extra)
    return {"comparison.csv": old.csv_text(FIELDS, comparison(info, data, focus, trials)),
            "RESULTS.md": render(settings, info, data, focus, trials)}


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
    print(f"Audited 805 inputs x 2 methods and {len(extra)} supplementary checks")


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
