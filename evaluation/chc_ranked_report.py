"""Compare guarded disjunctions and ranked directions, audit regressions and replay original CHC certificates."""

from __future__ import annotations

import argparse
import ast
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

from . import chc_baseline as base, chc_disjunctions_report as prev, chc_layers as bench
from . import chc_ranked as run, chc_report as old, pinned
from .chc_layers_report import delta, line, solved

B, C, D = run.METHODS
ARCH, CONTROL = "archived", "structure-only"
ALL = (ARCH, B, C, D)
PAIRS = ((ARCH, B), (ARCH, C), (ARCH, D), (B, C), (B, D), (C, D))
NAMES = {ARCH: "B 归档", B: "B 复跑", C: "C 守卫析取", D: "D 反例排序"}
FOCUS = "guarded bounds verified all three conditions"
FAMILIES = ("lustre/dragon", "lustre/firefly")
RAW = tuple(m + suffix for m in run.METHODS for suffix in (".csv", ".json"))
KINDS = ("guarded", "plain", "equality")
CHECKS = ("sha256", "method", *KINDS, *("drop_"+k for k in KINDS))
FIELDS = ("sha256", "input", "family", "group", "shape", "prior_gap", "lost_entry", "target",
          *(m + suffix for m in ALL for suffix in ("", "_ms", "_phase", "_queries", "_rounds")),
          "proof_delta", "violation_delta", "structure_only")
RECHECK_WORKERS = 4
TRIALS = 3
TRIAL_METHODS = {f"{m}#{i+1}": m for i in range(TRIALS) for m in run.METHODS}


def check_rows(ids, method, rows):
    common, result = [], []
    for row in rows:
        if row["method"] != method:
            raise ValueError("incorrect method")
        result.append(row)
        if row["reason"] == FOCUS:
            if method == B or row["phase"] != "pairs" or row["status"] != "PROVED":
                raise ValueError("invalid focus attribution")
            row = dict(row, phase="ice")
        common.append(dict(row, method=B))
    prev.check_rows(ids, B, common)
    return {r["sha256"]: r for r in result}


def cohort(info, data):
    return {h for h, r in info.items() if r["family"] in FAMILIES and r["prior_gap"]
            and data[ARCH][h]["status"] != "PROVED"}


def load(root):
    prior, info, archived = prev.load(prev.run.ARCHIVE)
    if prior[B]["solver_sha256"] != run.SOURCE:
        raise ValueError("reference changed")
    _, _, external = old.load(old.ARCHIVE)
    refs = {r["sha256"]: r["label"] for r in old.read_table(old.ARCHIVE/"references.csv", old.REFERENCES)}
    settings, data = {}, {ARCH: archived[B]}
    for m in run.METHODS:
        cfg = json.loads((root / (m+".json")).read_text())
        expected = dict(method=m, runner_sha256=base.sha(Path(run.__file__)),
                        settings_sha256=base.sha(Path(run.prev.__file__)),
                        worker_sha256=base.sha(Path(bench.__file__)), timer_sha256=base.sha(Path(base.__file__)),
                        timeout_ms=base.LIMIT_MS, address_space=base.LIMIT_AS, upstream=run.chc26.src.REVISION,
                        dev_sha256=run.chc26.PARTITIONS["dev"], z3_sha256=prior[B]["z3_sha256"])
        if not 1 <= cfg["workers"] <= cfg["cpus"] or any(cfg[k] != v for k, v in expected.items()):
            raise ValueError("unexpected runner, solver or limits")
        settings[m] = cfg
        data[m] = check_rows(info, m, old.read_table(root/(m+".csv"), bench.FIELDS))
    shared = [{k: v for k, v in cfg.items() if k not in ("method", "solver_sha256")} for cfg in settings.values()]
    if (shared[0] != shared[1] or shared[1] != shared[2] or settings[B]["solver_sha256"] != run.SOURCE
            or settings[C]["solver_sha256"] != settings[D]["solver_sha256"]):
        raise ValueError("inconsistent solver snapshots or settings")
    for h in info:
        votes = {**external[h], **{m: data[m][h] for m in ALL}}
        if old.conflicts(votes, refs[h]):
            raise ValueError(f"direction conflict on {h}")
        for m in (C, D):
            row = data[m][h]
            if row["phase"] == "pairs" and (info[h]["shape"] == "multi" or
                    (row["reason"] == FOCUS and info[h]["shape"] != "mixed")):
                raise ValueError("wrong profile for input")
    if Counter(info[h]["family"] for h in cohort(info, data)) != dict(zip(FAMILIES, (18, 17))):
        raise ValueError("target cohort changed")
    return settings, info, data


def targets(info, data):
    # Run all methods on the union of regressions under the same low load.
    prior = solved(data[ARCH]) | solved(data[B])
    lost = (prior - solved(data[C])) | ((prior | solved(data[C])) - solved(data[D]))
    return {CONTROL: cohort(info, data), **{k: lost for k in TRIAL_METHODS}}


def control(item, *, package):
    h, raw = item
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp)/"input.smt2"
        path.write_bytes(raw)
        cmd = ["prlimit", "--core=0", f"--as={base.LIMIT_AS}", "--", sys.executable, "-I", "-B",
               "-c", NO_HISTORY, str(package), str(bench.ROOT), str(path), str(base.LIMIT_MS)]
        row = base.measure(cmd, "quadratic", path.parent)
    row["reason"] = row["reason"].replace(str(package.parent), "<snapshot>").replace(str(bench.ROOT), "<project>")
    row["method"] = CONTROL
    return dict(sha256=h, **row)


# Disable only history-based ranking. Keep the same structural score and pools.
NO_HISTORY = """
import sys, json
from pathlib import Path
package, root, path = map(Path, sys.argv[1:4])
sys.path[:0] = [str(package.parent), str(root)]
from loopinv import ranked
from evaluation import chc_layers
original = ranked.directions
ranked.directions = lambda loop, history, enabled: original(loop, (), enabled)
print(json.dumps(chc_layers.worker("ranked-or", package, path, int(sys.argv[4]))))
"""


def diagnose(settings, info, data):
    work = targets(info, data)
    needed = set.union(*work.values())
    inputs = {h: raw for h, raw in run.chc26.load_dev() if h in needed}
    rows = []
    for m, ids in work.items():
        if not ids:
            continue
        method = D if m == CONTROL else TRIAL_METHODS.get(m,m)
        workers = min(settings[B]["workers"], RECHECK_WORKERS)
        with run.snapshot(method) as package, ThreadPoolExecutor(workers) as pool:
            if pinned.fingerprint(package) != settings[method]["solver_sha256"]:
                raise ValueError("source changed during the experiment")
            job = (partial(control, package=package) if m == CONTROL
                   else partial(bench.evaluate, method=method, package=package))
            print("Additional checks", m, len(ids), flush=True)
            rows.extend(dict(r, method=m) for r in pool.map(job, [(h, inputs[h]) for h in sorted(ids)]))
    return rows


def split(text):
    """Classify cuts in the printed conjunction, preserving the other conjuncts."""
    tree = ast.parse(text, mode="eval").body
    terms = tree.values if isinstance(tree, ast.BoolOp) and isinstance(tree.op, ast.And) else [tree]

    def kind(term):
        if isinstance(term, ast.Compare) and isinstance(term.ops[0], ast.Eq):
            if isinstance(term.left, ast.Name) and isinstance(term.comparators[0], ast.Name):
                return "equality"
        if isinstance(term, ast.BoolOp) and isinstance(term.op, ast.Or):
            arms = term.values
            cuts = sum(isinstance(a, ast.Compare) and isinstance(a.ops[0], (ast.LtE, ast.GtE))
                       for a in arms)
            if cuts == 2:
                if len(arms) == 2:
                    return "plain"
                if len(arms) == 3 and any(
                        (isinstance(a, ast.UnaryOp) and isinstance(a.op, ast.Not)) or
                        (isinstance(a, ast.Compare) and isinstance(a.ops[0], ast.NotEq)) for a in arms):
                    return "guarded"
        return None

    parts = [(kind(t), ast.unparse(t)) for t in terms]
    counts = {k: str(sum(tag == k for tag, _ in parts)) for k in KINDS}
    reduced = {k: " and ".join("("+s+")" for tag, s in parts if tag != k) or "True"
               for k in KINDS if int(counts[k])}
    return counts, reduced


def replay_one(item, *, package):
    h, raw, rows = item
    sys.path.insert(0, str(package.parent))
    try:
        from loopinv import chc
        from loopinv.ice import Budget, SearchStopped
        if Path(chc.__file__).parent != package:
            raise ValueError("wrong checker")
        program = chc.parse_chc(raw.decode(), timeout_ms=30000)
        extras = []
        for is_main, r in rows:
            budget = Budget(30000)
            if r["status"] == "VIOLATED":
                program.check_trace(json.loads(r["certificate"]), budget)
                continue
            program.check_invariant(r["certificate"], budget)
            if not is_main or r["reason"] != FOCUS:
                continue
            counts, reduced = split(r["certificate"])
            check = dict(sha256=h, method=r["method"], **counts, **{"drop_"+k: "" for k in KINDS})
            for tag, plain in reduced.items():
                try:
                    program.check_invariant(plain, Budget(30000))
                    outcome = "pass"
                except SearchStopped:
                    outcome = "unknown"
                except ValueError as exc:
                    if not str(exc).startswith("invariant violates "):
                        raise
                    outcome = str(exc).split()[2]
                check["drop_"+tag] = outcome
            extras.append(check)
        return len(rows), extras
    except Exception as exc:
        raise ValueError(f"failed to replay {h}") from exc
    finally:
        sys.path.pop(0)


def replay(data, extra, workers):
    def tasks():
        for h, raw in run.chc26.load_dev():
            rows = [(True, data[m][h]) for m in run.METHODS if old.decision(data[m][h])]
            rows += [(False, r) for r in extra if r["sha256"] == h and old.decision(r)]
            if rows:
                yield h, raw, rows
    with run.snapshot(B) as package, ProcessPoolExecutor(workers, mp_context=get_context("spawn")) as pool:
        checked = list(pool.map(partial(replay_one, package=package), tasks()))
    n = sum(size for size, _ in checked)
    if n != sum(len(solved(data[m])) for m in run.METHODS) + sum(map(old.decision, extra)):
        raise ValueError("missing replay")
    print(f"Replayed {n} certificates using frozen {run.COMMIT[:7]}", flush=True)
    return sorted((r for _, batch in checked for r in batch), key=lambda r: (r["sha256"], r["method"]))


def stage(row):
    return "focus" if row["reason"] == FOCUS else prev.stage(row)


def comparison(info, data, again):
    from .chc_guarded_report import change
    focus = cohort(info, data)
    for h in sorted(info):
        row = dict(info[h], target=int(h in focus))
        for m in ALL:
            r = data[m][h]
            row.update({m: r["status"], m+"_ms": r["elapsed_ms"], m+"_phase": stage(r),
                        m+"_queries": r["queries"], m+"_rounds": r["rounds"]})
        row.update(proof_delta=change(row[B], row[D], "PROVED"),
                   violation_delta=change(row[B], row[D], "VIOLATED"),
                   structure_only=again.get((CONTROL, h), ""))
        yield row


def render(settings, info, data, again, checks):
    stats = {m: old.measure(list(data[m].values())) for m in ALL}
    proofs = {m: solved(data[m], "PROVED") for m in ALL}
    bugs = {m: solved(data[m], "VIOLATED") for m in ALL}
    gain, lost = proofs[D]-proofs[B], proofs[B]-proofs[D]
    common = set.intersection(*(proofs[m] for m in run.METHODS))
    violations = set.intersection(*(bugs[m] for m in run.METHODS))
    work = targets(info, data)
    focus = work[CONTROL]
    workers = settings[B]["workers"]
    out = [
        "# CHC-COMP 2026 LIA-Lin 开发集的布尔守卫算术析取与方向排序", "",
        f"冻结 B 本轮证明 {len(proofs[B])} 项。D 证明 {len(proofs[D])} 项，"
        f"新增 {len(gain)}、丢失 {len(lost)}、净变化 {len(gain)-len(lost):+d}。"
        f"错误检出新增 {len(bugs[D]-bugs[B])}、丢失 {len(bugs[B]-bugs[D])}。"
        f"累计耗时相对同批 B 变化 {stats[D]['elapsed']/stats[B]['elapsed']-1:+.2%}。", "",
        "[逐程序对照](comparison.csv) · [B 复跑](arithmetic-or.csv) · [C](guarded-or.csv) · "
        "[D](ranked-or.csv) · [回退与排序消融复测](checks.csv) · [此前归档](../disjunctions/RESULTS.md)", "",
        f"主对照为 `{run.COMMIT[:7]}` 中的 `arithmetic-or`。三轮使用相同的 805 项去重开发集，按输入摘要排序，"
        f"{workers} 个并行槽，每项独立进程、10 秒、1 GiB。只传入匿名程序与算法配置。"
        "历史结果和程序族标签仅用于事后配对。最终留出集未运行。",
        "",
        "C 在单关系布尔混合程序上，优先尝试布尔守卫下的一元整数界和两个整数界的析取，必要时重试无守卫版本。"
        "D 按跨步使用、蕴含反例中的变化和正负样本的分离效果排序，并为单次使用的变量单独保留等式名额。"
        "新阶段使用 B 原有追加搜索预算的 45%，上限 1.8 秒。若失败，剩余时间仍留给 B 和末段证伪。", "",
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

    out += ["", "## 预先确定的 35 个差集程序", "",
            "按 B 归档仍未证明、历史外部基线已证明的两个程序族确定名单。其余同族输入仅计入开发集总表。", "",
            "| 程序族 | 项数 | B 证明 | C 证明 | D 证明 | D 相对 C 新增 | D 相对 C 丢失 | 仅结构排序证明 |",
            "|---|---:|---:|---:|---:|---:|---:|---:|"]
    for name, ids in [*( (f.split("/")[-1].upper(), {h for h in focus if info[h]["family"] == f})
                          for f in FAMILIES), ("合计", focus)]:
        out.append(line(name, len(ids), *(len(proofs[m] & ids) for m in run.METHODS),
                        len((proofs[D]-proofs[C]) & ids), len((proofs[C]-proofs[D]) & ids),
                        sum(again[CONTROL,h] == "PROVED" for h in ids)))
    out += ["", "仅结构排序沿用 D 的两个变量池，在方向排序时屏蔽首轮 ICE 的反例。"
            "这组补充实验并行度较低，只用于判断覆盖面，无法把 C 到 D 的全部变化归因于历史反例。", "",
            "| 方法 | 35 项累计秒 | 中位 ms | 获证项查询中位数 | 获证项最大 ms | 其余 770 项累计秒 |",
            "|---|---:|---:|---:|---:|---:|"]
    for m in run.METHODS:
        ts = [float(data[m][h]["elapsed_ms"]) for h in sorted(focus)]
        proved = focus & proofs[m]
        counts = [int(data[m][h]["queries"]) for h in proved]
        maximum = max((float(data[m][h]["elapsed_ms"]) for h in proved), default=0)
        out.append(line(NAMES[m], f"{sum(ts)/1000:.2f}", f"{median(ts):.1f}",
                        median(counts) if counts else "—", f"{maximum:.1f}" if proved else "—",
                        f"{stats[m]['elapsed']-sum(ts)/1000:.2f}"))

    groups = [("多关系", {h for h in info if info[h]["shape"] == "multi"}),
              ("单关系纯整数", {h for h in info if info[h]["shape"] == "integer"}),
              ("单关系含布尔", {h for h in info if info[h]["shape"] == "mixed"})]
    remaining = {h for h in info if info[h]["prior_gap"] and h not in proofs[ARCH]}
    groups.extend([("历史差集中 B 归档仍未证明", remaining),
                   ("其中多关系", remaining & groups[0][1]),
                   ("其中单关系纯整数", remaining & groups[1][1]),
                   ("其中单关系含布尔", remaining & groups[2][1])])
    out += ["", "| 程序集合 | 数量 | B 归档证明 | B 复跑证明 | C 证明 | D 证明 | 相对复跑新增 | 丢失 |",
            "|---|---:|---:|---:|---:|---:|---:|---:|"]
    for name, ids in groups:
        out.append(line(name, len(ids), *(len(proofs[m] & ids) for m in ALL), len(ids & gain), len(ids & lost)))
    out += ["", "后四行按 B 归档未覆盖的 Spacer 或 Golem 证明差集统计，不与前三行相加。", "",
            "## 重新计算相对 Spacer 或 Golem 的漏证", "",
            "固定外部基线的历史判定，对各版本重新计算差集，包含后来丢失的证明。", "",
            "| 版本 | 单关系布尔混合 | 多关系 | 单关系纯整数 | 合计 |",
            "|---|---:|---:|---:|---:|"]
    _, _, native = old.load(old.ARCHIVE)
    external = {h for h in info if any(native[h][k]["status"] == "PROVED" for k in ("spacer","golem"))}
    for m in ALL:
        ids = external - proofs[m]
        by_kind = Counter(info[h]["shape"] for h in ids)
        out.append(line(NAMES[m],by_kind["mixed"],by_kind["multi"],by_kind["integer"],len(ids)))
    out += ["", "## 相同成功集合的开销", "",
            "| 方法 | 共同证明数 | 证明累计秒 | 中位 ms | 证明查询数 | 共同检出数 | 检出累计秒 | 中位 ms | 检出查询数 |",
            "|---|---:|---:|---:|---:|---:|---:|---:|---:|"]

    def metrics(m, ids):
        ts = [float(data[m][h]["elapsed_ms"]) for h in sorted(ids)]
        return (len(ids), f"{sum(ts)/1000:.2f}", f"{median(ts):.1f}" if ts else "—",
                sum(int(data[m][h]["queries"]) for h in ids))

    for m in run.METHODS:
        out.append(line(NAMES[m], *metrics(m, common), *metrics(m, violations)))
    out += ["", "只对三轮都成功的程序比较查询次数。计数包括求解阶段显式的 SMT 检查，"
            "不包含量词消去内部操作、位运算、前端等价检查和最终证书重放。超时输入通常没有完整查询记录。", "",
            "| 集合 | 版本 | 导入累计秒 | 阶段与查询数均相同的项数 | 这些项端到端累计秒 |",
            "|---|---|---:|---:|---:|"]
    for label, ids in (("共同证明", common), ("共同检出", violations)):
        same = {h for h in ids if len({(data[m][h]["phase"], data[m][h]["queries"])
                                      for m in run.METHODS}) == 1}
        for m in run.METHODS:
            imported = sum(float(data[m][h]["import_ms"]) for h in sorted(ids))/1000
            out.append(line(label, NAMES[m], f"{imported:.2f}", len(same), metrics(m, same)[1]))
    out += ["", "导入耗时发生在运行搜索前，计入端到端耗时。相同的阶段和查询数仍可能对应不同的公式。"
            "主测每个配置一轮，耗时差异可能包含调度和机器负载的影响。", "",
            "## D 与同批 B 的耗时分解", "",
            "| 按最终判定分组 | 项数 | B 累计秒 | D 累计秒 | 差值秒 |",
            "|---|---:|---:|---:|---:|"]
    before, after = solved(data[B]), solved(data[D])
    for label, ids in (("共同证明", proofs[D] & proofs[B]), ("共同检出", bugs[D] & bugs[B]),
                       ("新增判定", after-before), ("丢失判定", before-after),
                       ("两轮均未判定", set(info)-(before | after))):
        if not ids:
            continue
        a, b = (sum(float(data[m][h]["elapsed_ms"]) for h in sorted(ids))/1000 for m in (B, D))
        out.append(line(label, len(ids), f"{a:.2f}", f"{b:.2f}", f"{b-a:+.2f}"))
    out += ["", "差值按 D 减去 B 计算。计时包含首轮 ICE，负数表示这组程序总耗时减少。"
            "各组均使用相同的输入配对，两轮均超时的程序按同样的 10 秒计费。", "",
            "## 证明来源与子句删除", "",
            "| 方法 | 新阶段获证 | 其中相对 B 新增 | 其中目标内新增 | 其他阶段新增 |",
            "|---|---:|---:|---:|---:|"]
    for m in (C, D):
        new = proofs[m]-proofs[B]
        reached = {h for h in proofs[m] if data[m][h]["reason"] == FOCUS}
        out.append(line(NAMES[m], len(reached), len(new & reached), len(new & reached & focus),
                        len(new-reached)))
    out += ["", "[删除重放](clauses.csv)只针对新阶段所产证书。按类别删除全部对应合取项，保留其余子句后，"
            "用冻结 B 核验原始 CHC。失败说明当前证书依赖此类子句，其他形态的证明仍可能存在。", "",
            "| 35 项内 | 子句类型 | 含此类证书 | 删除后仍通过 | 初始失败 | 归纳失败 | 安全失败 | 未定 |",
            "|---|---|---:|---:|---:|---:|---:|---:|"]
    for m in (C, D):
        for k, label in zip(KINDS, ("守卫下的二元析取", "无守卫二元析取", "变量等式"), strict=True):
            outcomes = Counter(r["drop_"+k] for r in checks if r["method"] == m and
                               r["sha256"] in focus and r["drop_"+k])
            out.append(line(NAMES[m], label, sum(outcomes.values()),
                            *(outcomes[x] for x in ("pass", "init", "step", "bad", "unknown"))))
    out += ["", "## 回退复测", "",
            f"取 B 归档或复跑已判定而 C 或 D 未判定，以及 C 已判定而 D 未判定的并集。各版本再跑 {TRIALS} 次，"
            f"最多 {min(workers, RECHECK_WORKERS)} 项并行。表内为复现次数，补充判定不替换主表。", "",
            "| 程序 | B 归档 | B 复跑 | C | D | B 复现 | C 复现 | D 复现 |",
            "|---|---|---|---|---|---:|---:|---:|"]
    for h in sorted(work[next(iter(TRIAL_METHODS))]):
        outcomes = [sum(again[k,h] in old.DECISIONS for k,name in TRIAL_METHODS.items() if name == m)
                    for m in run.METHODS]
        out.append(line("`"+info[h]["input"]+"`", *(data[m][h]["status"] for m in ALL), *outcomes))
    out += ["", "## 目标和其他判定变化逐项对照", "",
            "| 输入 | B 归档 | B 复跑 | C | D | C 阶段 | D 阶段 | 仅结构排序 | D 耗时 ms |",
            "|---|---|---|---|---|---|---|---|---:|"]
    for h in sorted(info, key=lambda h: (h not in focus, info[h]["input"])):
        if h not in focus and (len({data[m][h]["status"] for m in ALL}) == 1
                               or not any(old.decision(data[m][h]) for m in ALL)):
            continue
        out.append(line("`"+info[h]["input"]+"`", *(data[m][h]["status"] for m in ALL),
                        *(stage(data[m][h]) or "—" for m in (C, D)),
                        again.get((CONTROL,h),"—"), data[D][h]["elapsed_ms"]))
    out += ["", "focus 表示新增的单关系搜索。正式与补充实验的证明和路径均由冻结 B 在原始规则上重放。", ""]
    return "\n".join(out)


def generated(inputs, extra, checks):
    settings, info, data = inputs
    work = targets(info, data)
    expected = [(m, h) for m, ids in work.items() for h in sorted(ids)]
    if [(r["method"], r["sha256"]) for r in extra] != expected:
        raise ValueError("unpaired regression or timing controls")
    for m, ids in work.items():
        method = TRIAL_METHODS.get(m, D)
        check_rows(ids, method, (dict(r,method=method) for r in extra if r["method"] == m))
    for r in extra:
        decisions = {data[m][r["sha256"]]["status"] for m in ALL}
        if old.decision(r) and r["status"] not in decisions:
            raise ValueError("opposite decision in supplementary checks")
    again = {(r["method"], r["sha256"]): r["status"] for r in extra}
    expected = sorted((h,m) for m in (C,D) for h,r in data[m].items() if r["reason"] == FOCUS)
    if [(r["sha256"],r["method"]) for r in checks] != expected:
        raise ValueError("incomplete clause deletion data")
    for r in checks:
        row = data[r["method"]][r["sha256"]]
        counts, removed = split(row["certificate"])
        if any(counts[k]!=r[k] for k in KINDS):
            raise ValueError("incorrect certificate provenance")
        for tag in KINDS:
            outcome = r["drop_"+tag]
            if bool(outcome) != (tag in removed) or outcome not in ("","pass","init","step","bad","unknown"):
                raise ValueError("invalid deletion result")
    return {"comparison.csv": old.csv_text(FIELDS, comparison(info, data, again)),
            "RESULTS.md": render(settings, info, data, again, checks)}


def manifest(root):
    files = (*RAW, "clauses.csv", "checks.csv", "comparison.csv", "RESULTS.md")
    return "".join(f"{base.sha(root/name)}  {name}\n" for name in files)


def archive(root, dest, workers):
    if dest.exists() and any(dest.iterdir()):
        raise FileExistsError("choose an empty archive directory")
    inputs = load(root)
    extra = diagnose(*inputs)
    dest.mkdir(parents=True, exist_ok=True)
    (dest/"checks.csv").write_text(old.csv_text(bench.FIELDS, extra), encoding="utf-8")
    extra = list(old.read_table(dest/"checks.csv", bench.FIELDS))
    checks = replay(inputs[-1], extra, workers)
    (dest/"clauses.csv").write_text(old.csv_text(CHECKS, checks), encoding="utf-8")
    for name in RAW:
        shutil.copyfile(root/name, dest/name)
    for name, text in generated(inputs, extra, checks).items():
        (dest/name).write_text(text, encoding="utf-8")
    (dest/"SHA256SUMS").write_text(manifest(dest))


def audit(root, workers=0):
    inputs = load(root)
    extra = list(old.read_table(root/"checks.csv", bench.FIELDS))
    checks = list(old.read_table(root/"clauses.csv", CHECKS))
    files = generated(inputs, extra, checks)
    if (manifest(root) != (root/"SHA256SUMS").read_text()
            or any((root/name).read_text(encoding="utf-8") != v for name, v in files.items())):
        raise ValueError("archive mismatch")
    if workers and replay(inputs[-1], extra, workers) != checks:
        raise ValueError("clause replay changed")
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
