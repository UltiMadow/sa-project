"""Audit the dev-only CHC comparison, replay decisions, and attribute changes."""

from __future__ import annotations

import argparse
import ast
import csv
import json
import shutil
import sys
from collections import Counter
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor
from functools import partial
from multiprocessing import get_context
from pathlib import Path
from statistics import median

from . import chc_baseline as base, chc_guarded as run, chc_layers as bench
from . import chc_native_gap, chc_portfolio_report as prev, chc_report as old, pinned
from .chc_layers_report import delta, line, solved

E, B, C = run.METHODS
ARCH = "archived"
ALL = (ARCH, E, B, C)
PAIRS = ((ARCH, E), (ARCH, B), (ARCH, C), (E, B), (E, C), (B, C))
NAMES = {ARCH: "E 归档", E: "E 复跑", B: "B 部分提取", C: "B+C 守卫线性"}
RAW = tuple(m + suffix for m in run.METHODS for suffix in (".csv", ".json"))
CHECKS = ("sha256", "clauses", "unguarded", "failed_rule")
HINTS = ("sha256", "entry", "guards")
META = ("sha256", "input", "family", "group", "shape", "prior_gap", "lost_entry")
FIELDS = (*META, *(m + suffix for m in ALL for suffix in ("", "_ms", "_phase", "_queries", "_rounds")),
          "mask_proof", "guard_clauses", "without_guards", "proof_delta", "violation_delta")
RECHECK_WORKERS = 4
MASK_REASON = "guarded ICE verified all three conditions"


def check_rows(ids, method, rows):
    # All profiles retain the same early-BMC and retry contract.
    rows = list(rows)
    if any(r["method"] != method for r in rows):
        raise ValueError("incorrect method")
    prev.check_rows(ids, E, [dict(r, method=E) for r in rows])
    for r in rows:
        if r["reason"] == MASK_REASON and (method != C or r["status"] != "PROVED" or r["phase"] != "ice"):
            raise ValueError("invalid guarded ICE decision")
    return {r["sha256"]: r for r in rows}


def load(root):
    prior, meta, _, _, archived = prev.load(prev.run.ARCHIVE)
    if prior[E]["solver_sha256"] != run.SOURCE:
        raise ValueError("wrong archived main version")
    _, _, external = old.load(old.ARCHIVE)
    refs = {r["sha256"]: r["label"] for r in old.read_table(old.ARCHIVE/"references.csv", old.REFERENCES)}
    gap = chc_native_gap.select_gap(archived[E], external)
    with (bench.ROOT/"benchmarks/chc26/frontend/multi-dev.csv").open() as f:
        front = {r["sha256"]: r for r in csv.DictReader(f)}
    hints = json.loads((chc_native_gap.ARCHIVE / "hints.json").read_text())
    if len(gap) != 190 or gap.keys() != hints.keys() or meta.keys() != front.keys():
        raise ValueError("analysis cohort mismatch")
    info = {}
    for h, row in meta.items():
        kind = "multi" if front[h]["pc"] == "1" else "mixed" if int(front[h]["bool_slots"]) else "integer"
        entry = hints.get(h, {})
        lost = bool(entry.get("bool_eq") and not entry["entry_atoms"] and not entry["guard_atoms"])
        info[h] = dict(sha256=h, input=row["input"], family=row["family"], group=row["group"],
                       shape=kind, prior_gap=gap.get(h, ""), lost_entry=int(lost))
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
        data[m] = check_rows(meta, m, old.read_table(root/(m+".csv"), bench.FIELDS))
    shared = [{k: v for k, v in cfg.items() if k not in ("solver_sha256", "method")} for cfg in settings.values()]
    if (shared[0] != shared[1] or shared[1] != shared[2] or settings[E]["solver_sha256"] != run.SOURCE
            or settings[B]["solver_sha256"] != settings[C]["solver_sha256"]):
        raise ValueError("inconsistent solver snapshots or environment")
    for h in meta:
        votes = {**external[h], **{m: data[m][h] for m in ALL}}
        if old.conflicts(votes, refs[h]):
            raise ValueError(f"direction conflict on {h}")
    return settings, info, data


def hint_one(item, *, package):
    h, raw = item
    sys.path.insert(0, str(package.parent))
    try:
        from loopinv import chc
        from loopinv.model import ExpressionParser
        from loopinv.ice import Budget
        from loopinv.relational import partial_comparisons
        from loopinv.synthesis import syntax_atoms
        if Path(chc.__file__).parent != package:
            raise RuntimeError("unexpected syntax implementation")
        loop = chc.parse_chc(raw.decode(), timeout_ms=30000).loop
        parser, budget = ExpressionParser(loop.names), Budget(30000)

        def count(roots):
            partial = partial_comparisons(roots, loop.state, parser, budget)
            return len(syntax_atoms(parser, partial, budget))

        return dict(sha256=h, entry=count((loop.precondition,)) if not loop.syntax.entry_exact else 0,
                    guards=count(loop.syntax.missed_guards))
    finally:
        sys.path.pop(0)


def recovered_hints(settings, info, workers):
    tasks = [(h, raw) for h, raw in run.chc26.load_dev() if info[h]["lost_entry"]]
    with run.snapshot(B) as package, ProcessPoolExecutor(workers, mp_context=get_context("spawn")) as pool:
        if pinned.fingerprint(package) != settings[B]["solver_sha256"]:
            raise ValueError("predicate generation changed")
        return list(pool.map(partial(hint_one, package=package), sorted(tasks)))


def pending(data):
    controls = solved(data[ARCH]) | solved(data[E])
    return {B: controls - solved(data[B]), C: (controls | solved(data[B])) - solved(data[C])}


def diagnose(settings, data):
    missing = pending(data)
    ids = set.union(*missing.values())
    if not ids:
        return []
    inputs = {h: raw for h, raw in run.chc26.load_dev() if h in ids}
    rows = []
    for m, targets in missing.items():
        if not targets:
            continue
        with run.snapshot(m) as package, ThreadPoolExecutor(RECHECK_WORKERS) as pool:
            if pinned.fingerprint(package) != settings[m]["solver_sha256"]:
                raise ValueError("solver source changed before regression check")
            job = partial(bench.evaluate, method=m, package=package)
            print("Rechecking", m, len(targets), flush=True)
            rows.extend(pool.map(job, [(h, inputs[h]) for h in sorted(targets)]))
    return rows


def split_proof(text):
    """Mask decoding only emits a conjunction of atoms and two-arm guard clauses."""
    root = ast.parse(text, mode="eval").body
    terms = root.values if isinstance(root, ast.BoolOp) and isinstance(root.op, ast.And) else [root]
    plain = [t for t in terms if not (isinstance(t, ast.BoolOp) and isinstance(t.op, ast.Or))]
    return len(terms)-len(plain), " and ".join(ast.unparse(t) for t in plain) or "True"


def replay_one(item, *, package):
    h, raw, rows = item
    sys.path.insert(0, str(package.parent))
    try:
        from loopinv import chc
        from loopinv.ice import Budget, SearchStopped
        if Path(chc.__file__).parent != package:
            raise ValueError("wrong checker")
        program = chc.parse_chc(raw.decode(), timeout_ms=30000)
        extra = None
        for is_main, r in rows:
            budget = Budget(30000)
            if r["status"] == "VIOLATED":
                program.check_trace(json.loads(r["certificate"]), budget)
                continue
            program.check_invariant(r["certificate"], budget)
            if is_main and r["reason"] == MASK_REASON:
                count, plain = split_proof(r["certificate"])
                outcome, index = "none", ""
                if count:
                    try:
                        program.check_invariant(plain, Budget(30000))
                        outcome = "pass"
                    except SearchStopped:
                        outcome = "unknown"
                    except ValueError as exc:
                        if not str(exc).startswith("invariant violates "):
                            raise
                        _, _, outcome, _, index = str(exc).split()
                extra = dict(sha256=h, clauses=str(count), unguarded=outcome, failed_rule=index)
        return len(rows), extra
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
    return sorted((r for _, r in checked if r), key=lambda r: r["sha256"])


def change(a, b, status):
    return ("kept" if b == status else "lost") if a == status else ("new" if b == status else "")


def comparison(info, data, checks):
    for h in sorted(info):
        row = info[h].copy()
        for m in ALL:
            r = data[m][h]
            row.update({m: r["status"], m+"_ms": r["elapsed_ms"], m+"_phase": r["phase"],
                        m+"_queries": r["queries"], m+"_rounds": r["rounds"]})
        check = checks.get(h, {})
        row.update(mask_proof=int(bool(check)), guard_clauses=check.get("clauses", ""),
                   without_guards=check.get("unguarded", ""),
                   proof_delta=change(row[E], row[C], "PROVED"),
                   violation_delta=change(row[E], row[C], "VIOLATED"))
        yield row


def render(settings, info, data, extra, checks, hints):
    cfg = settings[C]
    stats = {m: old.measure(list(data[m].values())) for m in ALL}
    proofs = {m: solved(data[m], "PROVED") for m in ALL}
    bugs = {m: solved(data[m], "VIOLATED") for m in ALL}
    common = set.intersection(*(proofs[m] for m in run.METHODS))
    violations = set.intersection(*(bugs[m] for m in run.METHODS))
    gain, lost = proofs[C]-proofs[E], proofs[E]-proofs[C]
    clauses = {h for h, r in checks.items() if int(r["clauses"])}
    necessary = {h for h in clauses if checks[h]["unguarded"] in ("init", "step", "bad")}
    groups = {k: {h for h in info if info[h]["shape"] == k} for k in ("mixed", "multi", "integer")}
    out = [
        "# CHC-COMP 2026 LIA-Lin 开发集的部分谓词提取与守卫线性 ICE", "",
        f"同批 E 复跑证明 {len(proofs[E])} 项。B+C 证明 {len(proofs[C])} 项，"
        f"新增 {len(gain)}、丢失 {len(lost)}、净变化 {len(gain)-len(lost):+d}。"
        f"错误检出新增 {len(bugs[C]-bugs[E])}、丢失 {len(bugs[E]-bugs[C])}。"
        f"累计耗时相对 E 变化 {stats[C]['elapsed']/stats[E]['elapsed']-1:+.2%}。",
        "",
        "[逐项对照](comparison.csv) · [E 复跑](probe-first.csv) · [B](partial-atoms.csv) · "
        "[B+C](guarded-linear.csv) · [守卫删除实验](guards.csv) · [回退复测](recheck.csv) · "
        "[上一轮主版本](../portfolio/RESULTS.md) · [差集诊断](../native-gap/RESULTS.md)",
        "",
        "## 口径", "",
        f"以 `{run.COMMIT[:7]}` 的 `probe-first` 为主对照。另列上次归档，用于观察波动。"
        f"三轮均按摘要升序运行同一批 805 项去重开发集，每项独立进程、匿名输入、"
        f"{cfg['timeout_ms']/1000:g} 秒和 {cfg['address_space']//2**20} MiB，{cfg['workers']} 个并行槽。"
        "求解器只接收程序和配置。历史结果和参考标签只用于事后配对。最终留出集未运行。",
        "",
        "- E 采用按规模选池、前置 BMC 与有限重试。",
        "- B 在 E 上恢复未能完整转换的入口、出口和守卫中的可打印原子，仅用于搜索。"
        "若入口不完整，系数拟合不从占位 True 推断平移自由度。",
        "- B+C 在 B 上对单关系混合程序先用位集学习全局界、稀疏线性界和带布尔守卫的线性界。"
        "有限语言无法拟合时重放 ICE 历史，交回原有学习器。共享原来的时限和轮数。",
        "",
        "## 总体结果", "",
        "| 方法 | 证明 | 证明占 805 | 检出错误 | 已判定 | 未定 | 超时 | 异常 | 累计秒 | 每项均值 ms | PAR-2 ms |",
        "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|"]
    for m in ALL:
        r = stats[m]
        counts = r["counts"]
        out.append(line(NAMES[m], len(proofs[m]), old.rate(len(proofs[m]), len(info)), len(bugs[m]),
                        r["solved"], counts["UNKNOWN"] + counts["UNSUPPORTED"], counts["TIMEOUT"],
                        counts["ERROR"], f"{r['elapsed']:.2f}", f"{r['mean']:.1f}", f"{r['par2']:.1f}"))
    out += ["", "累计耗时为各独立进程的墙钟时间之和，包含启动、导入、证明或证伪和证书核验。"
            "超时按 10 秒计，提前退出按实际耗时计。PAR-2 对所有未判定项计 20 秒。证明占比的分母包含不安全程序。",
            "", "进程异常按日志分类。"]
    for m in ALL:
        issues = Counter(old.reason(r) for r in data[m].values() if r["status"] == "ERROR")
        out.append(f"- {NAMES[m]}，" + ("、".join(f"{k} {n} 项" for k, n in sorted(issues.items())) or "无异常"))
    out += ["", "## 按摘要配对", "",
            "| 对照 → 新配置 | 保留证明 | 新增证明 | 丢失证明 | 保留错误检出 | 新增检出 | 丢失检出 | 累计耗时变化 |",
            "|---|---:|---:|---:|---:|---:|---:|---:|"]
    for a, b in PAIRS:
        out.append(line(f"{NAMES[a]} → {NAMES[b]}", *delta(data[a], data[b], "PROVED"),
                        *delta(data[a], data[b], "VIOLATED"),
                        f"{stats[b]['elapsed']/stats[a]['elapsed']-1:+.2%}"))
    out += ["", "## 相同成功集合上的开销", "",
            "| 方法 | 共同证明数 | 证明累计秒 | 证明中位 ms | 证明查询总数 | 证明轮数中位 | 共同检出数 | 检出累计秒 | 检出中位 ms | 检出查询总数 |",
            "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|"]

    def metric(m, ids):
        ts = [float(data[m][h]["elapsed_ms"]) for h in sorted(ids)]
        return (len(ids), f"{sum(ts)/1000:.2f}", f"{median(ts):.1f}" if ts else "—",
                sum(int(data[m][h]["queries"]) for h in ids))

    for m in run.METHODS:
        rounds = [int(data[m][h]["rounds"]) for h in common]
        out.append(line(NAMES[m], *metric(m, common), median(rounds) if rounds else "—", *metric(m, violations)))
    out += ["", "只在三轮均证明或均检出的相同输入上比较。查询计数取求解器的 queries 字段，"
            "覆盖 ICE、BMC 及运行中调度的求解查询，未计入前端等价性与最终原始规则重放。"
            "位集运算消耗 CPU 时间，不增加 SMT 查询计数。超时进程一般没有完整的查询计数。",
            "", "## 变化来自哪些程序", "",
            "| 程序集合 | 规模 | E 归档 | E 复跑 | B | B+C | 相对复跑新增 | 丢失 | 新增中含守卫 |",
            "|---|---:|---:|---:|---:|---:|---:|---:|---:|"]
    subsets = [
        ("单关系含布尔", groups["mixed"]), ("多关系", groups["multi"]), ("单关系纯整数", groups["integer"]),
        ("历史 Spacer 或 Golem 差集", {h for h, r in info.items() if r["prior_gap"]}),
        ("历史两者共同差集", {h for h, r in info.items() if r["prior_gap"] == "spacer+golem"}),
        ("差集中入口及条件提示丢失", {h for h, r in info.items() if r["lost_entry"]}),
    ]
    for name, ids in subsets:
        out.append(line(name, len(ids), *(len(proofs[m] & ids) for m in ALL),
                        len(gain & ids), len(lost & ids), len(gain & clauses & ids)))
    out += ["", "后三行是按上一轮 E 归档定义的嵌套或交叉子集，不与前三行相加。"
            "B+C 同时改变了选择过程和候选表达能力，故增加的证明不能全部归因于布尔守卫。",
            "", "### 入口和分支条件是否重新提供候选", "",
            f"对上轮丢失入口和条件提示的 {len(hints)} 项，在计时外重建 [B 的增补原子](fragments.csv)。"
            f"{sum(int(r['entry'])>0 for r in hints)} 项恢复入口原子，"
            f"{sum(int(r['guards'])>0 for r in hints)} 项恢复条件原子。"
            f"两类原子数的中位数分别为 {median(int(r['entry']) for r in hints):g} 和 "
            f"{median(int(r['guards']) for r in hints):g}。这是按来源去重、与其他候选池合并前的数量。"
            "同一等式还可产生两个半空间，因此原子数可以超过比较式上限。",
            "", "### 证书究竟用了哪些守卫", "",
            f"位集选择器直接证明 {len(checks)} 项，其中 {len(clauses)} 项证书含守卫。"
            f"删除这些证书中的所有守卫子句后，{len(necessary)} 项不再通过原始规则检查。"
            f"相对本次 E 新增的 {len(gain)} 项中，{len(gain & checks.keys())} 项由位集选择器证明，"
            f"{len(gain & clauses)} 项使用了守卫，{len(gain & necessary)} 项删除守卫后验证失败。"
            "删除实验只能说明对应证书使用了这些条件，不能排除其他形式的证明。",
            "",
            "| 相对 E 新增的程序族 | 新增 | 位集直接证明 | 证书含守卫 | 删除后失效 |",
            "|---|---:|---:|---:|---:|"]
    for name, n in Counter(info[h]["family"] for h in sorted(gain)).most_common():
        ids = {h for h in gain if info[h]["family"] == name}
        out.append(line(name, n, len(ids & checks.keys()), len(ids & clauses), len(ids & necessary)))
    out += ["", "## 逐项变化与稳定性", "",
            f"对 B 和 B+C 相对前序配置或旧归档丢失的每项判定各做一次额外复测，最多并行 {RECHECK_WORKERS} 项，"
            "不改写主表。复测成功只说明有运行波动。表中路径均为开发集相对路径。",
            "", "| 输入 | E 归档 | E 复跑 | B | B+C | B 复测 | B+C 复测 |",
            "|---|---|---|---|---|---|---|"]
    again = {(r["method"], r["sha256"]): r["status"] for r in extra}
    for h in sorted(info, key=lambda h: info[h]["input"]):
        if len({data[m][h]["status"] for m in ALL}) == 1 or not any(old.decision(data[m][h]) for m in ALL):
            continue
        out.append(line("`"+info[h]["input"]+"`", *(data[m][h]["status"] for m in ALL),
                        *(again.get((m, h), "—") for m in (B, C))))
    out += ["", "所有正式运行及复测的成功证书均用 E 的冻结验证器独立重放。", ""]
    return "\n".join(out)


def generated(inputs, extra, rows, hints):
    settings, info, data = inputs
    if ([r["sha256"] for r in hints] != sorted(h for h, r in info.items() if r["lost_entry"])
            or any(min(int(r["entry"]), int(r["guards"])) < 0 for r in hints)):
        raise ValueError("incorrect partial hint cohort")
    expected = [(m, h) for m, ids in pending(data).items() for h in sorted(ids)]
    if [(r["method"], r["sha256"]) for r in extra] != expected:
        raise ValueError("unexpected regression retests")
    for m in (B, C):
        sub = [r for r in extra if r["method"] == m]
        check_rows(pending(data)[m], m, sub)
        for r in sub:
            h = r["sha256"]
            if old.decision(r) and not any(data[x][h]["status"] == r["status"] for x in ALL):
                raise ValueError("conflicting retest")
    checks = {r["sha256"]: r for r in rows}
    if len(checks) != len(rows) or set(checks) != {h for h, r in data[C].items() if r["reason"] == MASK_REASON}:
        raise ValueError("unpaired guard checks")
    for h, r in checks.items():
        count, _ = split_proof(data[C][h]["certificate"])
        if (int(r["clauses"]) != count or (count == 0) != (r["unguarded"] == "none")
                or r["unguarded"] not in ("none", "pass", "init", "step", "bad", "unknown")
                or bool(r["failed_rule"]) != (r["unguarded"] in ("init", "step", "bad"))):
            raise ValueError("invalid guard deletion result")
    return {"comparison.csv": old.csv_text(FIELDS, comparison(info, data, checks)),
            "RESULTS.md": render(settings, info, data, extra, checks, hints)}


def manifest(root):
    files = (*RAW, "recheck.csv", "guards.csv", "fragments.csv", "comparison.csv", "RESULTS.md")
    return "".join(f"{base.sha(root/name)}  {name}\n" for name in files)


def archive(root, dest, workers):
    if dest.exists() and any(dest.iterdir()):
        raise FileExistsError("choose an empty archive directory")
    inputs = load(root)
    extra = diagnose(inputs[0], inputs[-1])
    dest.mkdir(parents=True, exist_ok=True)
    (dest/"recheck.csv").write_text(old.csv_text(bench.FIELDS, extra), encoding="utf-8")
    extra = list(old.read_table(dest/"recheck.csv", bench.FIELDS))
    hints = recovered_hints(inputs[0], inputs[1], workers)
    (dest/"fragments.csv").write_text(old.csv_text(HINTS, hints))
    guards = replay(inputs[-1], extra, workers)
    (dest/"guards.csv").write_text(old.csv_text(CHECKS, guards))
    for name in RAW:
        shutil.copyfile(root/name, dest/name)
    for name, text in generated(inputs, extra, guards, hints).items():
        (dest/name).write_text(text, encoding="utf-8")
    (dest/"SHA256SUMS").write_text(manifest(dest))


def audit(root, workers=0):
    inputs = load(root)
    extra = list(old.read_table(root/"recheck.csv", bench.FIELDS))
    guards = list(old.read_table(root/"guards.csv", CHECKS))
    hints = list(old.read_table(root/"fragments.csv", HINTS))
    files = generated(inputs, extra, guards, hints)
    if (manifest(root) != (root/"SHA256SUMS").read_text()
            or any((root/name).read_text(encoding="utf-8") != v for name, v in files.items())):
        raise ValueError("archive mismatch")
    if workers and replay(inputs[-1], extra, workers) != guards:
        raise ValueError("guard replay changed")
    print(f"Audited 805 inputs x 3 methods, {len(extra)} regression checks, {len(guards)} mask proofs")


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
