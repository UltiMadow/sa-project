"""Rebuild M5 inputs and certificates and tabulate paired changes."""

from __future__ import annotations

import argparse
import json
import math
from collections import Counter
from pathlib import Path
from statistics import median

import z3

from . import m5, m44_report, modular, phase, synthetic_modular
from .congruence import Congruence, InvariantParser
from .ice import Disjunction, dot
from .linear import branch_arms
from .m41_report import audit_profiles, total
from .m42bc_report import count
from .suites import dump, suite_label


def check_without_modular(loop, invariant, remove=None):
    """Drop the specified top-level conjuncts, or all modular terms by default."""
    terms = invariant.split(" and ")
    if remove is None:
        remove = {t for t in terms if "%" in t}
    plain = " and ".join(term for term in terms if term not in remove) or "True"
    parser = InvariantParser(loop.names)
    expr = parser.parse(plain, "without congruences")
    now, later = (parser.boolean(expr, point) for point in (loop.state, loop.next_state))
    queries = (z3.And(loop.precondition, z3.Not(now)),
               z3.And(now, loop.guard, loop.transition, z3.Not(later)),
               z3.And(now, loop.exit_condition, z3.Not(loop.postcondition)))
    solver = z3.Solver()
    solver.set(timeout=10000)
    solver.add(z3.Or(*queries))
    return str(solver.check())


def validate_phase(loop, row, stats, counts):
    info = stats["phase"]
    atoms = info["atoms"]
    if (not 0 <= info["regions"] <= phase.MAX_REGIONS
            or not 0 <= len(atoms) <= info["proposed"] <= phase.MAX_CONDITIONAL
            or not 0 <= info["queries"] <= int(row["generation_queries"]) - stats["queries"]
            or not 0 <= info["elapsed_ms"] <= float(row["elapsed_ms"]) - stats["elapsed_ms"] + 0.002
            or (info["tried"] and not stats["tried"])
            or (info["incompatible"] and (atoms or not info["proposed"]))
            or (info["proposed"] and not (info["regions"] and (info["queries"] or info["incompatible"])))
            or (not info["tried"] and any(info[k] for k in ("regions", "queries", "elapsed_ms")))):
        raise ValueError("invalid conditional discovery statistics")
    if not atoms:
        return set()
    skips = {s.display(loop.names): s for s in phase.phase_skips(branch_arms(loop))}
    printed = set()
    parser = InvariantParser(loop.names)
    for a in atoms:
        skip = skips.get(a["skip"])
        origin, direction = tuple(a["origin"]), tuple(a["direction"])
        m, r = a["modulus"], a["residue"]
        gp, gd = a["positive_gcd"], a["motion_gcd"]
        if (skip is None or len(origin) != len(loop.names) or len(direction) != len(loop.names)
                or any(type(x) is not int for x in origin) or skip.holds(origin)
                or math.gcd(*direction) != 1 or min(gp, gd) < 0
                or m not in modular.divisors(gp) + modular.divisors(gd) or gp % m
                or r != dot(direction, origin) % m or a["rejected"] < 1 or a["edges"] < 0
                or a["source"] not in ("positive", "crossing", "model")):
            raise ValueError("invalid conditional candidate")
        text = Disjunction(skip, Congruence(direction, m, r)).display(loop.names)
        expr = parser.parse(text, "conditional candidate")
        now, later = (parser.boolean(expr, state) for state in (loop.state, loop.next_state))
        solver = z3.Solver()
        solver.set(timeout=10000)
        solver.add(z3.Or(z3.And(loop.precondition, z3.Not(now)),
                         z3.And(now, loop.guard, loop.transition, z3.Not(later))))
        if solver.check() != z3.unsat:
            raise ValueError("conditional candidate is not inductive")
        counts["conditional_checks"] += 1
        printed.add(text)
    if len(printed) != len(atoms):
        raise ValueError("duplicate conditional candidate")
    counts["conditional_atoms"] += len(printed)
    used = printed.intersection(row["invariant"].split(" and "))
    if used:
        counts["proofs_using_conditional"] += 1
        result = check_without_modular(loop, row["invariant"], used)
        row["without_conditional"] = result
        counts["without_conditional_" + result] += 1
    return printed


def validate(loop, row, counts):
    # Preserve the full M4.4 checks on routing, budgets, traces and property probes.
    m44_report.validate(loop, dict(row, profile="both-fresh"), counts)
    stats = json.loads(row["modular"])
    mode = m5.ALL_PROFILES[row["profile"]]
    if mode == "off" or not json.loads(row["routing"]):
        if stats or "%" in row["invariant"]:
            raise ValueError("unexpected modular search")
        return
    atoms = stats["atoms"]
    pruned = stats.get("entry_pruned", 0) + stats.get("motion_pruned", 0)
    if (stats["mode"] != mode or not 0 <= stats["queries"] <= int(row["generation_queries"])
            or not 0 <= stats["directions"] <= modular.MAX_DIRECTIONS
            or not 0 <= stats["elapsed_ms"] <= float(row["elapsed_ms"]) + 0.001
            or stats["prefix"] not in (0, 1, 3) or stats["positives"] < 0
            or pruned < 0 or (mode != "gcd-screened" and pruned)
            or len(atoms) + pruned > modular.MAX_ATOMS
            or (not stats["tried"] and (atoms or pruned or stats["queries"] or stats["directions"]))):
        raise ValueError("invalid modular search statistics")
    printed = set()
    for a in atoms:
        direction = tuple(a["direction"])
        m, r = a["modulus"], a["residue"]
        gp, gd = a["positive_gcd"], a["motion_gcd"]
        if (len(direction) != len(loop.names) or math.gcd(*direction) != 1
                or not 2 <= m <= modular.MAX_MODULUS or not 0 <= r < m
                or min(gp, gd) < 0 or gp % m
                or (mode == "parity" and m != 2)
                or (mode != "parity" and m not in modular.divisors(gp) + modular.divisors(gd))
                or (loop.deltas is not None and gd != modular.projected_gcd(direction, loop.deltas))
                or (mode == "gcd-screened" and loop.deltas is not None and gd % m)):
            raise ValueError("invalid modular candidate")
        printed.add(Congruence(direction, m, r).display(loop.names))
    if ("phase" in stats) != (mode == "gcd-phase"):
        raise ValueError("conditional profile mismatch")
    conditional = validate_phase(loop, row, stats, counts) if "phase" in stats else set()
    used = {x for x in row["invariant"].split(" and ") if "%" in x}
    if len(printed) != len(atoms) or not used <= printed | conditional:
        raise ValueError("unrecorded or duplicate modular candidate")
    counts["modular_atoms"] += len(atoms)
    counts["proofs_using_congruence"] += bool(used)
    if used:
        row["without_modular"] = check_without_modular(loop, row["invariant"])
        counts["without_modular_" + row["without_modular"]] += 1


def audit(root: Path, suite: str, followup=False, conditional=False):
    expected, selected = m5.experiment(suite, root, followup, conditional)
    config = json.loads((root / suite / "config.json").read_text(encoding="utf-8"))
    if suite in m5.REPEATS and (not selected or config["workers"] != 1):
        raise ValueError("invalid serial comparison")
    inputs = None
    extra = {}
    if expected["suite"] == "modular":
        data = json.loads(m5.MANIFEST.read_text(encoding="utf-8"))
        extra["reference_audit"] = synthetic_modular.validate(data)
        inputs = m5.synthetic_inputs()
    return audit_profiles(root / suite, config, expected, validate, selected=selected, inputs=inputs, **extra)


def summary(data: dict, workers: int, suite: str) -> str:
    profiles = tuple(next(iter(data.values())))
    repeat = suite in m5.REPEATS
    synthetic = suite.startswith("modular")
    label = "Synthetic-Modular" if synthetic else "开发集"
    conditional = "gcd-phase" in profiles
    if "gcd-screened" in profiles:
        label += "（候选筛选）"
    if repeat:
        label += "差异复测"
    version = "M5.3" if conditional else "M5"
    lines = [f"# {version} {label}", "",
             f"每个输入和方法独立启动进程，最多同时运行 {workers} 个进程。每次 10 秒、128 轮。"
             "基线为同轮 M4.4 both-fresh，所有策略使用相同的性质候选、线性模板和时间门限。"
             "累计时间包含未定结果，不计输入生成、等价核验、进程启动及离线复核。", ""]
    if repeat:
        lines += ["只重跑主实验中至少两种策略判定不同的输入。表中的比例仅适用于复测子集。", ""]
    if synthetic:
        lines += ["证明率只统计具有参考证明的安全输入。错误程序计入总耗时和查询数，在误证列单独核对。", ""]
    eligible = {k for k,g in data.items() if not synthetic or g["both-fresh"]["expected"] == "valid"}
    proved = {p: {k for k,g in data.items() if g[p]["status"] == "PROVED"} for p in profiles}
    base = proved["both-fresh"]
    lines += ["| 方法 | 证明 | 证明率 | 新增 | 丢失 | 秒数 | 中位 ms | 查询 | 轮数 | " +
              ("误证 |" if synthetic else "原版 / 改写获证 |"),
              "| --- |" + " ---: |"*9]
    for p in profiles:
        rows = [g[p] for g in data.values()]
        ok = proved[p] & eligible
        originals = sum(not k[2] for k in ok)
        last = str(len(proved[p] - eligible)) if synthetic else f"{originals} / {len(ok)-originals}"
        rate = f"{len(ok)/len(eligible):.2%}" if eligible else "—"
        lines.append(f"| {p} | {len(ok)}/{len(eligible)} | {rate} | {len(ok-base)} | {len(base-ok)} | "
                     f"{total(rows):.3f} | {median(float(r['elapsed_ms']) for r in rows):.1f} | "
                     f"{count(rows,'queries'):,} | {count(rows,'rounds'):,} | {last} |")
    if conditional:
        gained, lost = proved["gcd-phase"] - proved["gcd"], proved["gcd"] - proved["gcd-phase"]
        lines += ["", f"相对同轮全局 gcd，gcd-phase 新增 {len(gained)} 个证明，丢失 {len(lost)} 个证明。"]
    lines += ["", "## 分组对照", "",
              "| 数据集或族 | 方法 | 获证 / 输入 | 含同余项的证明 | 秒数 | 查询 | 生成查询 | 选解查询 | 验证查询 |",
              "| --- | --- |" + " ---: |"*7]
    for split in dict.fromkeys(k[0] for k in data):
        for p in profiles:
            rows = [g[p] for k,g in data.items() if k[0] == split]
            ok = sum(r["status"] == "PROVED" for r in rows)
            mod = sum("%" in r["invariant"] for r in rows)
            qs = " | ".join(f"{count(rows, key):,}" for key in
                            ("queries", "generation_queries", "selection_queries", "verification_queries"))
            lines.append(f"| {suite_label(split)} | {p} | {ok}/{len(rows)} | {mod} | {total(rows):.3f} | {qs} |")
    prefix = "全局" if conditional else ""
    lines += ["", "## 候选生成", "",
              "只有普通合取选解失败后才尝试扩充。模数统计按加入池中的原子计数，发现时间已包含在总耗时中。"
              "含同余项不代表该项对证明不可或缺。", "",
              f"| 方法 | 触发输入 | {'全局原子' if conditional else '加入原子'} | 步长筛除 | 入口筛除 | "
              f"含同余项的证明 | 去除后失效 | {prefix}发现查询 | {prefix}发现秒数 |",
              "| --- |" + " ---: |"*8]
    for p in profiles[1:]:
        rows = [g[p] for g in data.values()]
        stats = [json.loads(r["modular"]) for r in rows]
        hist = Counter(a["modulus"] for s in stats for a in s.get("atoms", []))
        tried = sum(bool(s.get("tried")) for s in stats)
        motion, entry, queries, ms = (sum(s.get(k, 0) for s in stats)
                                      for k in ("motion_pruned", "entry_pruned", "queries", "elapsed_ms"))
        lines.append(f"| {p} | {tried} | {sum(hist.values())} | {motion} | {entry} | "
                     f"{sum('%' in r['invariant'] for r in rows)} | "
                     f"{sum(r.get('without_modular') == 'sat' for r in rows)} | {queries} | {ms/1000:.3f} |")
    if conditional:
        lines += ["", "下表单独统计条件同余。只有全部全局候选无法拟合当前 ICE 样本时才触发。"
                  "样本不相容指加入建议项后仍找不到符合已有反例的合取。", "",
                  "| 触发输入 | 提议原子 | 样本不相容输入 | 加入原子 | 含条件同余的证明 | 只去除条件项后失效 | 发现查询 | 发现秒数 |",
                  "| ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |"]
        rows = [g["gcd-phase"] for g in data.values()]
        stats = [json.loads(r["modular"]).get("phase", {}) for r in rows]
        lines.append(f"| {sum(bool(s.get('tried')) for s in stats)} | {sum(s.get('proposed', 0) for s in stats)} | "
                     f"{sum(bool(s.get('incompatible')) for s in stats)} | {sum(len(s.get('atoms', [])) for s in stats)} | "
                     f"{sum('without_conditional' in r for r in rows)} | "
                     f"{sum(r.get('without_conditional') == 'sat' for r in rows)} | "
                     f"{sum(s.get('queries', 0) for s in stats)} | {sum(s.get('elapsed_ms', 0) for s in stats)/1000:.3f} |")
    scope = "同余项" if conditional else "全局同余项"
    lines += ["", f"去除后失效指删掉当前证明中的全部{scope}后，Z3 对其余合取找到了反例。"
              "这只检验该份证明的依赖性，不能排除另有纯线性证明。"]
    lines += ["", "## " + ("逐输入结果" if synthetic or repeat else "逐输入判定差异"), "",
              "每格为判定或停机原因及候选轮数。", "",
              "| 组别 | 程序 | 版本 | " + " | ".join(profiles) + " |", "| --- | --- | --- |" + " --- |"*len(profiles)]
    for (split, name, k), group in data.items():
        if not synthetic and not repeat and len({r["status"] for r in group.values()}) == 1:
            continue
        cells = [f"{group[p]['stop'] or group[p]['status']} / {group[p]['rounds']}" for p in profiles]
        lines.append(f"| {suite_label(split)} | {name} | {k or '原版'} | " + " | ".join(cells) + " |")
    return "\n".join(lines) + "\n"


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--results", type=Path, default=m5.OUTPUT)
    parser.add_argument("--output-dir", type=Path, default=m5.OUTPUT)
    parser.add_argument("--suite", choices=m5.SUITES, default="dev")
    trial = parser.add_mutually_exclusive_group()
    trial.add_argument("--followup", action="store_true")
    trial.add_argument("--phase", action="store_true")
    args = parser.parse_args()
    if args.followup or args.phase:
        subdir = "phase" if args.phase else "followup"
        args.results /= subdir
        args.output_dir /= subdir
    if args.suite in m5.REPEATS and not m5.experiment(args.suite, args.results, args.followup, args.phase)[1]:
        parser.exit(0, "No disagreements to rerun.\n")
    data, report = audit(args.results, args.suite, args.followup, args.phase)
    out = args.output_dir / args.suite
    dump(out / "audit.json", report)
    (out / "comparison.md").write_text(summary(data, report["workers"], args.suite), encoding="utf-8")
    print({k:v for k,v in report.items() if k != "reference_audit"})
