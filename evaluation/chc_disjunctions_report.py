"""Pair on-demand ICE clauses, audit regressions and replay original CHC certificates."""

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

from . import chc_baseline as base, chc_locations_report as prev, chc_layers as bench
from . import chc_disjunctions as run, chc_report as old, pinned
from .chc_layers_report import delta, line, solved

E, A, B = run.METHODS
ARCH, CONTROL = "archived", "continue-only"
ALL = (ARCH, E, A, B)
PAIRS = ((ARCH, E), (ARCH, A), (ARCH, B), (E, A), (E, B), (A, B))
NAMES = {ARCH: "E 归档", E: "E 复跑", A: "A 布尔扩展", B: "A+B 算术析取"}
REASONS = {"continued guard search verified all three conditions": "continued",
           "Boolean pairs verified all three conditions": "boolean",
           "arithmetic disjunctions verified all three conditions": "arithmetic"}
RAW = tuple(m + suffix for m in run.METHODS for suffix in (".csv", ".json"))
KINDS = ("bit_pair","double_guard","arithmetic")
CHECKS = ("sha256", "method", *KINDS, "drop_boolean", "drop_arithmetic")
FIELDS = (*prev.prev.META, "residual", *(m + suffix for m in ALL for suffix in
          ("", "_ms", "_phase", "_queries", "_rounds")),
          "proof_delta", "violation_delta", "A_recheck", "B_recheck", "continue_only")
RECHECK_WORKERS = 4
TRIALS = 3
TRIAL_METHODS = {f"{m}#{i+1}":m for i in range(TRIALS) for m in run.METHODS}


def check_rows(ids, method, rows):
    rows = list(rows)
    common = []
    for row in rows:
        if row["method"] != method:
            raise ValueError("incorrect method")
        local = row["phase"] == "pairs"
        stage = REASONS.get(row["reason"])
        if (local != bool(stage) or local and (method == E or row["status"] != "PROVED"
                or stage == "arithmetic" and method != B or method == CONTROL and stage != "continued")):
            raise ValueError("invalid clause attribution")
        common.append(dict(row, method=E, phase="ice" if local else row["phase"]))
    prev.check_rows(ids, E, common)
    return {r["sha256"]: r for r in rows}


def load(root):
    prior, info, archived = prev.load(prev.run.ARCHIVE)
    if prior[E]["solver_sha256"] != run.SOURCE:
        raise ValueError("reference changed")
    _, _, external = old.load(old.ARCHIVE)
    refs = {r["sha256"]: r["label"] for r in old.read_table(old.ARCHIVE/"references.csv", old.REFERENCES)}
    settings, data = {}, {ARCH: archived[E]}
    for m in run.METHODS:
        cfg = json.loads((root / (m+".json")).read_text())
        expected = dict(method=m, runner_sha256=base.sha(Path(run.__file__)),
                        settings_sha256=base.sha(Path(run.prev.__file__)),
                        worker_sha256=base.sha(Path(bench.__file__)), timer_sha256=base.sha(Path(base.__file__)),
                        timeout_ms=base.LIMIT_MS, address_space=base.LIMIT_AS, upstream=run.chc26.src.REVISION,
                        dev_sha256=run.chc26.PARTITIONS["dev"], z3_sha256=prior[E]["z3_sha256"])
        if not 1 <= cfg["workers"] <= cfg["cpus"] or any(cfg[k] != v for k, v in expected.items()):
            raise ValueError("unexpected runner, solver or limits")
        settings[m] = cfg
        data[m] = check_rows(info, m, old.read_table(root/(m+".csv"), bench.FIELDS))
    shared = [{k: v for k, v in cfg.items() if k not in ("method", "solver_sha256")} for cfg in settings.values()]
    if (shared[0] != shared[1] or shared[1] != shared[2] or settings[E]["solver_sha256"] != run.SOURCE
            or settings[A]["solver_sha256"] != settings[B]["solver_sha256"]):
        raise ValueError("inconsistent solver snapshots or settings")
    for h in info:
        votes = {**external[h], **{m: data[m][h] for m in ALL}}
        if old.conflicts(votes, refs[h]):
            raise ValueError(f"direction conflict on {h}")
        for m in (A,B):
            row = data[m][h]
            if row["phase"] == "pairs" and (info[h]["shape"] == "multi" or
                    (m == A and info[h]["shape"] != "mixed")):
                raise ValueError("wrong pair profile for input")
    return settings, info, data


def targets(data):
    controls = solved(data[ARCH]) | solved(data[E])
    wins = {h for m in (A, B) for h, r in data[m].items() if r["phase"] == "pairs"} - solved(data[E])
    work = {A: controls - solved(data[A]), B: (controls | solved(data[A])) - solved(data[B]), CONTROL: wins}
    regressions = work[A] | work[B]
    if regressions:
        work.update({key: regressions for key in TRIAL_METHODS})
    return work


def control(item, *, package):
    h, raw = item
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp)/"input.smt2"
        path.write_bytes(raw)
        cmd = ["prlimit", "--core=0", f"--as={base.LIMIT_AS}", "--", sys.executable, "-I", "-B",
               "-c", NO_PAIRS, str(package), str(bench.ROOT), str(path), str(base.LIMIT_MS)]
        row = base.measure(cmd, "quadratic", path.parent)
    row["reason"] = row["reason"].replace(str(package.parent), "<snapshot>").replace(str(bench.ROOT), "<project>")
    row["method"] = CONTROL
    return dict(sha256=h, **row)


# Keep B's extra time and old bank, but disable the separator in a fresh child.
NO_PAIRS = """
import sys, json
from pathlib import Path
package, root, path = map(Path, sys.argv[1:4])
sys.path[:0] = [str(package.parent), str(root)]
from loopinv import disjunctions
from evaluation import chc_layers
disjunctions.Separators.select = lambda self: None
print(json.dumps(chc_layers.worker("arithmetic-or", package, path, int(sys.argv[4]))))
"""


def diagnose(settings, data):
    work = targets(data)
    needed = set.union(*work.values())
    inputs = {h: raw for h, raw in run.chc26.load_dev() if h in needed}
    rows = []
    for m, ids in work.items():
        if not ids:
            continue
        method = B if m == CONTROL else TRIAL_METHODS.get(m,m)
        workers = min(settings[E]["workers"], RECHECK_WORKERS)
        with run.snapshot(method) as package, ThreadPoolExecutor(workers) as pool:
            if pinned.fingerprint(package) != settings[method]["solver_sha256"]:
                raise ValueError("source changed during the experiment")
            job = (partial(control, package=package) if m == CONTROL
                   else partial(bench.evaluate, method=method, package=package))
            print("Additional checks", m, len(ids), flush=True)
            rows.extend(dict(r, method=m) for r in pool.map(job, [(h, inputs[h]) for h in sorted(ids)]))
    return rows


def split(text):
    """Classify only printed clauses from the new phase, not arbitrary CHC formulae."""
    def parts(t):
        if isinstance(t, ast.BoolOp) and isinstance(t.op, ast.Or):
            return [p for x in t.values for p in parts(x)]
        return [t]

    tree = ast.parse(text, mode="eval").body
    terms = tree.values if isinstance(tree, ast.BoolOp) and isinstance(tree.op, ast.And) else [tree]
    kinds = []
    for term in terms:
        arms = parts(term)
        # Boolean columns decode as "not (bit == value)". Numeric columns
        # always decode as "<=". A single guarded inequality predates A.
        nb = sum(isinstance(x, ast.UnaryOp) and isinstance(x.op, ast.Not) for x in arms)
        kind = {(2,2):"bit_pair",(3,2):"double_guard",(2,0):"arithmetic"}.get((len(arms),nb))
        kinds.append((kind, ast.unparse(term)))
    counts = {k: str(sum(kind == k for kind, _ in kinds)) for k in KINDS}
    reduced = {}
    for tag, remove in (("boolean", KINDS[:2]),("arithmetic", KINDS[2:])):
        if any(k in remove for k, _ in kinds):
            reduced[tag] = " and ".join("("+s+")" for k,s in kinds if k not in remove) or "True"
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
            if not is_main or r["phase"] != "pairs":
                continue
            counts, reduced = split(r["certificate"])
            check = dict(sha256=h, method=r["method"], **counts, drop_boolean="", drop_arithmetic="")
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
    with run.snapshot(E) as package, ProcessPoolExecutor(workers, mp_context=get_context("spawn")) as pool:
        checked = list(pool.map(partial(replay_one, package=package), tasks()))
    n = sum(size for size, _ in checked)
    if n != sum(len(solved(data[m])) for m in run.METHODS) + sum(map(old.decision, extra)):
        raise ValueError("missing replay")
    print(f"Replayed {n} certificates using frozen {run.COMMIT[:7]}", flush=True)
    return sorted((r for _, batch in checked for r in batch), key=lambda r: (r["sha256"], r["method"]))


def stage(row):
    return REASONS.get(row["reason"], prev.stage(row))


def comparison(info, data, again):
    for h in sorted(info):
        row = info[h].copy()
        row["residual"] = int(bool(row["prior_gap"]) and data[ARCH][h]["status"]!="PROVED")
        for m in ALL:
            r = data[m][h]
            row.update({m: r["status"], m+"_ms": r["elapsed_ms"], m+"_phase": stage(r),
                        m+"_queries": r["queries"], m+"_rounds": r["rounds"]})
        row.update(proof_delta=prev.prev.change(row[E], row[B], "PROVED"),
                   violation_delta=prev.prev.change(row[E], row[B], "VIOLATED"),
                   A_recheck=again.get((A,h),""), B_recheck=again.get((B,h),""),
                   continue_only=again.get((CONTROL,h),""))
        yield row




def render(settings, info, data, again, checks):
    stats = {m: old.measure(list(data[m].values())) for m in ALL}
    proofs = {m: solved(data[m], "PROVED") for m in ALL}
    bugs = {m: solved(data[m], "VIOLATED") for m in ALL}
    gain, lost = proofs[B]-proofs[E], proofs[E]-proofs[B]
    common = set.intersection(*(proofs[m] for m in run.METHODS))
    violations = set.intersection(*(bugs[m] for m in run.METHODS))
    work = targets(data)
    workers = settings[E]["workers"]
    out = [
        "# CHC-COMP 2026 LIA-Lin 开发集的按需布尔组合与算术析取", "",
        f"冻结 E 本轮证明 {len(proofs[E])} 项。A+B 证明 {len(proofs[B])} 项，"
        f"新增 {len(gain)}、丢失 {len(lost)}、净变化 {len(gain)-len(lost):+d}。"
        f"错误检出新增 {len(bugs[B]-bugs[E])}、丢失 {len(bugs[E]-bugs[B])}。"
        f"累计耗时相对同批 E 变化 {stats[B]['elapsed']/stats[E]['elapsed']-1:+.2%}。", "",
        "[逐程序对照](comparison.csv) · [E 复跑](location-masks.csv) · [A](boolean-pairs.csv) · "
        "[A+B](arithmetic-or.csv) · [回退与禁用扩展复测](checks.csv) · [此前归档](../locations/RESULTS.md)", "",
        f"主对照为 `{run.COMMIT[:7]}` 中的 `location-masks`。三轮使用相同的 805 项去重开发集，按输入摘要排序，"
        f"{workers} 个并行槽，每项独立进程、10 秒、1 GiB。只传入匿名程序与算法配置。"
        "历史结果和程序族标签仅用于事后配对。最终留出集未运行。",
        "",
        "A 和 A+B 保留 E 的原始 ICE、早期 BMC 及位置搜索。若仍未判定，A 在含布尔的单关系输入上继续原守卫搜索，"
        "必要时加入布尔文字间的析取和两个布尔位共同守卫的整数界。A+B 在此基础上允许两个整数界析取，"
        "也处理单关系纯整数输入。多关系仍沿用 E。额外阶段最多 384 轮、剩余时间的 70% 且上限 5.5 秒，"
        "与末段 BMC 共享外部预算。[按子句类别删除实验](clauses.csv)单独重放。",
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
    groups.extend([("历史差集中 E 归档仍未证明", remaining),
                   ("其中多关系", remaining & groups[0][1]),
                   ("其中单关系纯整数", remaining & groups[1][1]),
                   ("其中单关系含布尔", remaining & groups[2][1])])
    out += ["", "| 程序集合 | 数量 | E 归档证明 | E 复跑证明 | A 证明 | A+B 证明 | 相对复跑新增 | 丢失 |",
            "|---|---:|---:|---:|---:|---:|---:|---:|"]
    for name, ids in groups:
        out.append(line(name, len(ids), *(len(proofs[m] & ids) for m in ALL), len(ids & gain), len(ids & lost)))
    out += ["", "后四行按 E 归档未覆盖的 Spacer 或 Golem 证明差集统计，不与前三行相加。", "",
            "## 重新计算相对 Spacer 或 Golem 的漏证", "",
            "固定外部基线的历史判定，对各版本重新计算差集，包含后来丢失的证明。", "",
            "| 版本 | 单关系布尔混合 | 多关系 | 单关系纯整数 | 合计 |",
            "|---|---:|---:|---:|---:|"]
    _, _, native = old.load(old.ARCHIVE)
    external = {h for h in info if any(native[h][k]["status"] == "PROVED" for k in ("spacer","golem"))}
    if external - proofs[ARCH] != remaining:
        raise ValueError("residual cohort changed")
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
            "不包含量词消去内部操作、位运算、前端等价检查和最终证书重放。超时输入通常没有完整查询记录。",
            "", "## A+B 与同批 E 的耗时分解", "",
            "| 按最终判定分组 | 项数 | E 累计秒 | A+B 累计秒 | 差值秒 |",
            "|---|---:|---:|---:|---:|"]
    before, after = solved(data[E]), solved(data[B])
    for label, ids in (("共同证明", proofs[B] & proofs[E]), ("共同检出", bugs[B] & bugs[E]),
                       ("新增判定", after-before), ("丢失判定", before-after),
                       ("两轮均未判定", set(info)-(before | after))):
        if not ids:
            continue
        a, b = (sum(float(data[m][h]["elapsed_ms"]) for h in sorted(ids))/1000 for m in (E, B))
        out.append(line(label, len(ids), f"{a:.2f}", f"{b:.2f}", f"{b-a:+.2f}"))
    out += ["", "差值按 A+B 减去 E 计算。计时包含首轮 ICE，负数表示这组程序总耗时减少。"
            "各组均使用相同的输入配对，两轮均超时的程序按同样的 10 秒计费。", "",
            "## 新证明来自哪一步", "",
            "| 配置与阶段 | 全部证明 | 其中相对复跑新增 | 其中相对归档新增 | 端到端中位 ms |",
            "|---|---:|---:|---:|---:|"]
    for m in (A, B):
        for key,label in (("continued","继续搜索旧模板"),("boolean","布尔组合"),("arithmetic","算术析取"),("other","原流程")):
            if m == A and key == "arithmetic":
                continue
            ids = {h for h in proofs[m] if REASONS.get(data[m][h]["reason"],"other") == key}
            out.append(line(NAMES[m]+" / "+label,len(ids),len(ids-proofs[E]),len(ids-proofs[ARCH]),metrics(m,ids)[2]))
    out += ["", "来源按证书中使用的子句分类。同时含布尔组合与算术析取的证书归到算术析取。继续搜索旧模板表示"
            "后段搜到的证书没有新增形式的子句。额外时间本身也可能带来收益。", "",
            "## 删除证书中的新子句", "",
            "逐类从完整证书移除相应合取项，再对原始 Horn 规则核验。失效说明这份证书依赖该类子句，"
            "不能据此断言不存在其他形式的证明。", "",
            "| 配置 | 含两布尔文字 | 含双守卫 | 删除布尔扩展后失效 / 含该类 | 删除算术析取后失效 / 含该类 |",
            "|---|---:|---:|---:|---:|"]
    for m in (A,B):
        selected = [r for r in checks if r["method"] == m]

        def impact(k):
            outcomes = [r[k] for r in selected if r[k]]
            return f"{sum(v in ('step','bad','init') for v in outcomes)} / {len(outcomes)}"

        out.append(line(NAMES[m], *(sum(int(r[k])>0 for r in selected) for k in KINDS[:2]),
                        impact("drop_boolean"),impact("drop_arithmetic")))
    out += ["", "## 回退与额外预算的复测", ""]
    for m in (A,B):
        success = sum(again[m,h] in old.DECISIONS for h in work[m])
        out.append(f"- {NAMES[m]} 相对历史 E 及同批前序版本的判定并集有 {len(work[m])} 个回退，"
                   f"复测恢复 {success} 个。")
    recovered = sum(again[CONTROL,h] == "PROVED" for h in work[CONTROL])
    out += [f"- 对同批 E 未解决、A 或 A+B 在追加阶段证明的 {len(work[CONTROL])} 项，"
            f"保留 A+B 的额外搜索时间和原守卫库，禁用新子句，复现 {recovered} 项证明。", "",
            f"补充实验每项仍限 10 秒和 1 GiB，最多 {min(workers, RECHECK_WORKERS)} 项并行。"
            "仅复测有变化的子集。耗时与判定可能随调度波动，复测不替换主表结果。", "",
            "| A+B 新增证明来源 | 数量 | 禁用扩展仍可证明 |",
            "|---|---:|---:|"]
    for k,label in (("continued","沿用原模板"),("boolean","布尔组合"),("arithmetic","算术析取")):
        added = {h for h in gain if stage(data[B][h]) == k}
        out.append(line(label,len(added),sum(again[CONTROL,h]=="PROVED" for h in added)))
    out += ["", "### 在三个配置中配对复测所有回退项", "",
            f"每种配置另跑 {TRIALS} 次，单元格为复现原判定的次数。逐次证书见 checks.csv 中带 # 编号的记录。", "",
            "| 输入 | 类型 | E | A | A+B |",
            "|---|---|---:|---:|---:|"]
    for h in sorted(work[A] | work[B]):
        outcomes = [sum(again[k,h] in old.DECISIONS for k,name in TRIAL_METHODS.items() if name==m)
                    for m in run.METHODS]
        out.append(line("`"+info[h]["input"]+"`",info[h]["shape"],*outcomes))
    out += ["",
            "## 逐项判定变化", "",
            "| 输入 | E 归档 | E 复跑 | A | A+B | A 阶段 | A+B 阶段 | A 复测 | A+B 复测 | 禁用扩展 |",
            "|---|---|---|---|---|---|---|---|---|---|"]
    for h in sorted(info, key=lambda h: info[h]["input"]):
        if len({data[m][h]["status"] for m in ALL}) == 1 or not any(old.decision(data[m][h]) for m in ALL):
            continue
        out.append(line("`"+info[h]["input"]+"`",*(data[m][h]["status"] for m in ALL),
                        *(stage(data[m][h]) or "—" for m in (A,B)),
                        *(again.get((m,h),"—") for m in (A,B,CONTROL))))
    out += ["", "原始证书和错误路径由冻结 E 的验证器逐条重放。", ""]
    return "\n".join(out)


def generated(inputs, extra, checks):
    settings, info, data = inputs
    work = targets(data)
    expected = [(m, h) for m, ids in work.items() for h in sorted(ids)]
    if [(r["method"], r["sha256"]) for r in extra] != expected:
        raise ValueError("unpaired regression or timing controls")
    for m, ids in work.items():
        method = TRIAL_METHODS.get(m,m)
        check_rows(ids, method, (dict(r,method=method) for r in extra if r["method"] == m))
    for r in extra:
        decisions = {data[m][r["sha256"]]["status"] for m in ALL}
        if old.decision(r) and r["status"] not in decisions:
            raise ValueError("opposite decision in supplementary checks")
    again = {(r["method"], r["sha256"]): r["status"] for r in extra}
    expected = sorted((h,m) for m in (A,B) for h,r in data[m].items() if r["phase"] == "pairs")
    if [(r["sha256"],r["method"]) for r in checks] != expected:
        raise ValueError("incomplete clause deletion data")
    for r in checks:
        row = data[r["method"]][r["sha256"]]
        counts, removed = split(row["certificate"])
        kind = "arithmetic" if "arithmetic" in removed else "boolean" if removed else "continued"
        if stage(row) != kind or any(counts[k]!=r[k] for k in KINDS):
            raise ValueError("incorrect certificate provenance")
        for tag in ("boolean","arithmetic"):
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
    extra = diagnose(inputs[0], inputs[-1])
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
