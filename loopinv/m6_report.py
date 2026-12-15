"""Replay M6 evidence, verify full and reduced proofs, and compare paired runs."""

from __future__ import annotations

import argparse
import csv
import json
import math
from pathlib import Path
from statistics import median

import z3

from . import affine, m5, m5_report, m6, m44_report, synthetic_modular
from .affine_proof import explain
from .ice import Counterexample, Predicate, dot
from .m41_report import audit_profiles, total
from .m42bc_report import count
from .suites import dump, suite_label
from .templates import Evidence


def check_evidence(loop, events):
    """Check each concrete sample against the program, independently of reachability."""
    history = []
    for kind, p, q in events:
        if (len(p) != len(loop.state) or any(type(v) is not int for v in p)
                or (q is not None and (len(q) != len(p) or any(type(v) is not int for v in q)))
                or (kind == "preservation") != (q is not None)):
            raise ValueError("invalid sample dimension")
        if kind == "initialization":
            formula = loop.precondition
        elif kind == "exit":
            formula = z3.And(loop.exit_condition, z3.Not(loop.postcondition))
        elif kind == "preservation":
            formula = z3.And(loop.guard, loop.transition)
        else:
            raise ValueError("invalid sample kind")
        values = tuple(p) + tuple(q or ())
        bindings = [(x, z3.IntVal(v)) for x, v in zip(loop.state + loop.next_state, values)]
        if not z3.is_true(z3.simplify(z3.substitute(formula, *bindings))):
            raise ValueError("sample not justified by program")
        history.append(Counterexample(kind, tuple(p), tuple(q) if q is not None else None))
    return history


def validate(loop, row, counts):
    profile = row["profile"]
    mode = m6.PROFILES[profile]
    base = dict(row, profile="both-fresh" if profile == "both-fresh" else "gcd-phase")
    if row["split"] == "replay":
        m44_report.validate(loop, dict(row, profile="both-fresh"), counts)
        if json.loads(row["modular"]):
            raise ValueError("unexpected modular replay")
    else:
        m5_report.validate(loop, base, counts)
    s = json.loads(row["affine"])
    if mode == "off" or not json.loads(row["routing"]) or row["split"] == "replay":
        if s:
            raise ValueError("unexpected affine search")
        return
    sizes, atoms, start = s["sizes"], s["atoms"], s["start"]
    if (s["mode"] != mode or not 0 <= s["elapsed_ms"] <= float(row["elapsed_ms"]) + 0.001
            or (start and not affine.WINDOW <= start <= int(row["rounds"]))
            or (not start and (atoms or sizes or s["stop"]))
            or len(atoms) > affine.MAX_ATOMS or len(sizes) > affine.MAX_ROUNDS
            or not len(sizes) <= int(row["rounds"]) - start
            or any(n < 1 for n in sizes) or any(a <= b for a, b in zip(sizes, sizes[1:]))
            or s["stop"] not in ("", "no-new-atoms", "no-separator", "no-survivors", "round-cap")
            or (s["stop"] == "round-cap" and len(sizes) != affine.MAX_ROUNDS)
            or len(s["evidence"]) != (start + len(sizes) - 1 if sizes else 0)):
        raise ValueError("invalid affine trial counters")
    history = check_evidence(loop, s["evidence"])
    counts["affine_samples"] += len(history)
    positive = Evidence.collect(history[:start]).positive
    if history and (not positive or sum(e.next_state is not None for e in history[start-affine.WINDOW:start])
                    < affine.MIN_STEPS):
        raise ValueError("unjustified trigger")
    updates = loop.syntax.updates
    fresh = set()
    for item in atoms:
        a, b = tuple(item["coefficients"]), item["bound"]
        global_atom = item["source"] == "global"
        index = item["branch"]
        if (len(a) != len(loop.names) or any(type(v) is not int for v in a)
                or math.gcd(*a) != 1 or type(b) is not int
                or item["source"] not in ("global", "branch") or item["equality"] is not global_atom
                or (global_atom and (mode == "branches" or index is not None))
                or (not global_atom and (mode == "directions" or type(index) is not int
                                        or not 0 <= index < len(updates)))
                or not 2 <= sum(v != 0 for v in a) <= (3 if global_atom else 2)):
            raise ValueError("invalid affine direction")
        for update in (updates if global_atom else [updates[index]]):
            # Directly substitute the original affine RHS into the proposed form.
            if (sum(v*t.constant for v, t in zip(a, update)) or
                    any(sum(v*t.coefficients[j] for v, t in zip(a, update)) != a[j]
                        for j in range(len(a)))):
                raise ValueError("direction is not conserved on the claimed branch")
        if positive:
            values = {dot(a, p) for p in positive}
            if max(values) != b or (global_atom and len(values) != 1):
                raise ValueError("invalid affine intercept")
        fresh.add(Predicate(a, b, global_atom).display(loop.names))
    if len(fresh) != len(atoms):
        raise ValueError("duplicate affine candidate")
    counts["affine_atoms"] += len(atoms)
    if sizes and not s["stop"] and row["status"] == "PROVED":
        parts = row["invariant"].split(" and ")
        if not fresh.intersection(parts) or len(parts) != sizes[-1]:
            raise ValueError("affine proof does not match the trial")
        row["removed"] = m5_report.check_without_modular(loop, row["invariant"], fresh)
        row["explanation"] = explain(loop, row["invariant"], s["evidence"])
        counts["affine_proofs"] += 1
        counts["explanation_checks"] += row["explanation"]["checks"]
        counts["without_affine_" + row["removed"]] += 1


def audit(root, suite):
    expected, selected = m6.experiment(suite, root)
    config = json.loads((root / suite / "config.json").read_text(encoding="utf-8"))
    if suite in m6.REPEATS and (not selected or config["workers"] != 1):
        raise ValueError("invalid repeat")
    extra = {}
    if expected["suite"] == "modular":
        data = json.loads(m5.MANIFEST.read_text(encoding="utf-8"))
        extra["reference_audit"] = synthetic_modular.validate(data)
    data, report = audit_profiles(root / suite, config, expected, validate, selected=selected,
                                   inputs=m6.inputs(expected["suite"]), **extra)
    report["certificates"] = [
        dict(split=k[0], case=k[1], coefficient=k[2], profile=p, without_new=r["removed"], **r["explanation"])
        for k, g in data.items() for p, r in g.items() if "explanation" in r
    ]
    if suite in m6.REPEATS:
        changes = []
        with (root / expected["suite"] / "results.csv").open(encoding="utf-8", newline="") as file:
            for old in csv.DictReader(file):
                key = old["split"], old["case"], old["coefficient"]
                if key in data:
                    row = data[key][old["profile"]]
                    row["previous"] = old["status"]
                    if row["status"] != row["previous"]:
                        changes.append(dict(case=key[1], coefficient=key[2], profile=row["profile"],
                                            before=row["previous"], after=row["status"]))
        report["repeat_changes"] = changes
    return data, report

def summary(data, workers, suite):
    source = m6.REPEATS.get(suite, suite)
    title = {"dev": "开发集", "modular": "Synthetic-Modular", "scale": "Scalability"}[source]
    repeat = suite in m6.REPEATS
    lines = [f"# M6 {title}" + ("差异复测" if repeat else ""), "",
             f"每项运行独立进程，每批最多 {workers} 个进程，预算 10 秒与 128 轮。"
             "累计时间和查询包含未定结果，排除进程启动、换元核验和离线证明分析。"
             "新增与丢失均以同轮 gcd-phase 为直接对照。", ""]
    if repeat:
        lines += ["只复测主实验中至少两种配置判定不同的输入。", ""]
        changes = [r for g in data.values() for r in g.values() if r.get("previous",r["status"]) != r["status"]]
        lines += [f"相对主实验，{len(data)*len(m6.PROFILES)} 次判定中有 {len(changes)} 次变化。", ""]
        for r in changes:
            lines.append(f"- {r['case']}（{r['coefficient'] or '原版'}）的 {r['profile']} 从 "
                         f"{r['previous']} 变为 {r['status']}。")
        if changes:
            lines.append("")
    if source == "modular":
        lines += ["证明率只使用已验证安全的 24 个输入或其中的复测子集，误证单列。", ""]
    if source == "scale":
        lines += ["完整合成只统计 full 和 variables。固定样本 replay 只测选解，单独列在下方。", ""]
    full = {k: v for k,v in data.items() if k[0] != "replay"}
    profiles = tuple(m6.PROFILES)
    eligible = {k for k,g in full.items() if source != "modular" or g["M6"]["expected"] == "valid"}
    solved = {p: {k for k,g in full.items() if g[p]["status"] == "PROVED"} for p in profiles}
    base = solved["gcd-phase"]
    lines += ["| 方法 | 获证 | 证明率 | 新增 | 丢失 | 误证 | 累计秒 | 中位 ms | 查询 | 轮数 |",
              "| --- |" + " ---: |"*9]
    for p in profiles:
        rows = [g[p] for g in full.values()]
        if not rows:
            break
        ok = solved[p]
        bad = sum(r["expected"] == "invalid" and r["status"] == "PROVED" for r in rows)
        rate = f"{len(ok)/len(eligible):.2%}" if eligible else "—"
        lines.append(f"| {p} | {len(ok)}/{len(eligible)} | {rate} | {len(ok-base)} | {len(base-ok)} | {bad} | "
                     f"{total(rows):.3f} | {median(float(r['elapsed_ms']) for r in rows):.1f} | "
                     f"{count(rows,'queries'):,} | {count(rows,'rounds'):,} |")
    if source == "dev" and not repeat:
        lines += ["", "| 方法 | 原版获证 | 改写获证 | 原版获证后的改写保留 | 保留率 |",
                  "| --- | ---: | ---: | ---: | ---: |"]
        originals = {k for k in full if not k[2]}
        for p, ok in solved.items():
            available = {k for k in full if k[2] and (*k[:2], "") in ok}
            retained = len(available & ok)
            ratio = f"{retained/len(available):.2%}" if available else "—"
            lines.append(f"| {p} | {len(originals & ok)}/{len(originals)} | "
                         f"{len(ok-originals)}/{len(full)-len(originals)} | {retained}/{len(available)} | {ratio} |")
    lines += ["", "## 分组结果", "", "| 组别 | 计数 | " + " | ".join(profiles) + " |",
              "| --- | --- |" + " ---: |"*len(profiles)]
    groups = [(suite_label(split), [k for k in data if k[0]==split]) for split in dict.fromkeys(k[0] for k in data)]
    if source == "dev":
        groups += [(n, [k for k in data if k[1] == n]) for n in ("lam4inv_186","lam4inv_187")]
        groups.append(("M6 目标子集", [k for k in data
                                     if k[1] == "lam4inv_187" or (k[1] == "lam4inv_186" and k[2])]))
    for label, keys in groups:
        if not keys:
            continue
        replay = keys[0][0] == "replay"
        status = "CONSISTENT" if replay else "PROVED"
        results = [sum(data[k][p]["status"] == status for k in keys) for p in profiles]
        lines.append(f"| {label} | " + ("样本一致" if replay else "获证") + " | "
                     + " | ".join(f"{n}/{len(keys)}" for n in results) + " |")
        lines.append(f"| {label} | 累计秒 | " + " | ".join(
            f"{total([data[k][p] for k in keys]):.3f}" for p in profiles) + " |")
        lines.append(f"| {label} | 查询 | " + " | ".join(
            f"{count([data[k][p] for k in keys], 'queries'):,}" for p in profiles) + " |")
    lines += ["", "## M6 候选与证书", "",
              "直接证明指由临时合取通过三个验证条件。删项失效只说明本份证明依赖新增项。"
              "分支排除要求循环守卫与分支条件可满足，加入已验证不变量后不可满足。", "",
              "| 方法 | 启动输入 | 新增项 | 尝试轮数 | 直接证明 | 删项失效 | 排除分支的证明 | 构造与选解秒 |",
              "| --- |" + " ---: |"*7]
    for p in profiles[2:]:
        rows = [g[p] for g in full.values()]
        stats = [json.loads(r["affine"]) for r in rows]
        lines.append(f"| {p} | {sum(bool(s.get('start')) for s in stats)} | "
                     f"{sum(len(s.get('atoms',[])) for s in stats)} | {sum(len(s.get('sizes',[])) for s in stats)} | "
                     f"{sum('removed' in r for r in rows)} | {sum(r.get('removed')=='sat' for r in rows)} | "
                     f"{sum(bool(r.get('explanation',{}).get('blocked')) for r in rows)} | "
                     f"{sum(s.get('elapsed_ms',0) for s in stats)/1000:.3f} |")
    lines += ["", "## 判定差异及目标样例", "",
              "各格为判定或停机原因及轮数。", "",
              "| 组别 | 样例 | 改写 | " + " | ".join(profiles) + " |",
              "| --- | --- | --- |" + " --- |"*len(profiles)]
    for (split,name,k),g in data.items():
        if (source != "modular" and name not in ("lam4inv_186","lam4inv_187")
                and len({r["status"] for r in g.values()}) == 1):
            continue
        cells = [f"{g[p]['stop'] or g[p]['status']} / {g[p]['rounds']}" for p in profiles]
        lines.append(f"| {suite_label(split)} | {name} | {k or '原版'} | " + " | ".join(cells) + " |")
    return "\n".join(lines) + "\n"


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--results", type=Path, default=m6.OUTPUT)
    parser.add_argument("--output-dir", type=Path, default=m6.OUTPUT)
    parser.add_argument("--suite", choices=m6.SUITES, default="dev")
    args = parser.parse_args()
    if args.suite in m6.REPEATS and not m6.experiment(args.suite, args.results)[1]:
        parser.exit(0, "No disagreements to rerun.\n")
    data, report = audit(args.results, args.suite)
    out = args.output_dir / args.suite
    dump(out / "audit.json", report)
    (out / "comparison.md").write_text(summary(data, report["workers"], args.suite), encoding="utf-8")
    print({k:v for k,v in report.items() if k not in ("certificates","reference_audit")})
