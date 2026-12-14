"""Check M4.4 property witnesses and proofs, then summarize paired measurements."""

from __future__ import annotations

import argparse
import json
import math
from pathlib import Path
from statistics import median

import z3

from . import m42bc, m43, m43_report, m44
from .m41_report import audit_profiles, total
from .m42bc_report import count
from .properties import MODES, PropertyCandidate
from .suites import dump, suite_label

TARGETS = ("disj_4", "lam4inv_192", "lam4inv_193")


def check_example(loop, kind, example) -> int:
    """Independently ground the failed VC with the saved concrete state(s)."""
    phase = example["phase"]
    now = loop.postcondition if kind == "Q" else z3.Or(loop.precondition, loop.postcondition)
    variables = loop.state
    values = example["state"]
    after = example["next_state"]
    if (after is not None) != (phase == "preservation"):
        raise ValueError("invalid property successor")
    if phase == "initialization":
        formula = z3.And(loop.precondition, z3.Not(now))
        queries = 1
    elif phase == "preservation":
        later = z3.substitute(now, *zip(loop.state, loop.next_state))
        formula = z3.And(now, loop.guard, loop.transition, z3.Not(later))
        if len(values) != len(loop.names):
            raise ValueError("wrong source dimension")
        variables += loop.next_state
        values = values + after
        queries = 2
    elif phase == "exit":
        formula = z3.And(now, loop.exit_condition, z3.Not(loop.postcondition))
        queries = 3
    else:
        raise ValueError("unknown failure phase")
    if len(values) != len(variables) or any(type(v) is not int for v in values):
        raise ValueError("invalid property witness")
    ground = z3.substitute(formula, *[(v, z3.IntVal(x)) for v, x in zip(variables, values)])
    if not z3.is_true(z3.simplify(ground)):
        raise ValueError("property counterexample does not refute the candidate")
    return queries


def validate(loop, row, counts):
    mode = (m44.PROFILES | m44.FOLLOWUP)[row["profile"]]
    s = json.loads(row["properties"])
    base = dict(row, profile="adaptive")
    if mode == "off" or row["split"] == "replay":
        if s != {}:
            raise ValueError("unexpected property probe")
        m43_report.validate(loop, base, counts)
        return

    attempts = s["attempts"]
    kinds = [e["kind"] for e in attempts]
    rounds = int(row["rounds"])
    hit = s["hit"]
    if (s["mode"] != mode or tuple(kinds) != MODES[mode][:len(kinds)]
            or len(attempts) > rounds or not math.isfinite(s["elapsed_ms"])
            or not 0 <= s["elapsed_ms"] <= float(row["elapsed_ms"]) + 0.001):
        raise ValueError("inconsistent property statistics")
    queries, examples = 0, set()
    screened = False
    interrupted = False
    proved = ""
    for event in attempts:
        if proved or interrupted or screened:
            raise ValueError("probe after terminal event")
        outcome = event["outcome"]
        if outcome == "proved":
            proved = event["kind"]
            queries += 3
        elif outcome == "refuted":
            example = event["example"]
            queries += check_example(loop, event["kind"], example)
            if mode == "selective" and example["phase"] == "preservation":
                if event["kind"] == "Q":
                    check = PropertyCandidate(loop, "P_or_Q")
                    screened = not check.holds(example["next_state"])
                entry = z3.substitute(loop.precondition, *[(v, z3.IntVal(x))
                                      for v, x in zip(loop.state, example["state"])])
                if z3.is_true(z3.simplify(entry)):
                    examples.add(json.dumps(example, sort_keys=True))
            else:
                examples.add(json.dumps(example, sort_keys=True))
            counts["property_witnesses"] += 1
        elif outcome == "interrupted":
            interrupted = True
        else:
            raise ValueError("bad property outcome")
    if s.get("screened") != ("P_or_Q" if screened else None):
        raise ValueError("invalid property screening")
    counts["screened"] += int(screened)
    if (proved != hit or not queries <= s["queries"] <= queries + 3 * int(interrupted)
            or s["queries"] > int(row["verification_queries"])):
        raise ValueError("inconsistent property queries")
    if hit:
        if (row["status"] != "PROVED" or rounds != len(attempts) or int(row["queries"]) != queries
                or s["replayed"] or int(row["linear_queries"]) or json.loads(row["routing"])
                or row["invariant"] != PropertyCandidate(loop, hit).display(loop.names)):
            raise ValueError("invalid property proof")
        counts["direct_" + hit] += 1
        base["profile"] = "sequential"  # No router was built on a direct proof.
    elif not json.loads(row["routing"]):
        if row["status"] != "UNKNOWN" or rounds != len(attempts) or s["replayed"]:
            raise ValueError("unexpected early termination")
        base["profile"] = "sequential"
    else:
        expected = len(examples) if mode != "both-fresh" else 0
        if (interrupted or len(attempts) + int(screened) != len(MODES[mode]) or s["replayed"] != expected):
            raise ValueError("invalid ICE feedback count")
        counts["seeded_examples"] += expected
    m43_report.validate(loop, base, counts)


def audit(root: Path, suite: str, followup: bool = False) -> tuple[dict, dict]:
    expected, selected = m44.experiment(suite, root, followup)
    config = json.loads((root / suite / "config.json").read_text(encoding="utf-8"))
    if suite in m43.REPEATS and (not selected or config["workers"] != 1):
        raise ValueError("invalid serial comparison")
    return audit_profiles(root / suite, config, expected, validate, selected=selected,
                          inputs=m42bc.scale_inputs() if expected["scaling"] else None)

def hits(rows, kind):
    return sum(json.loads(r["properties"]).get("hit") == kind for r in rows)


def summary(data: dict, workers: int, suite: str) -> str:
    profiles = tuple(next(iter(data.values())))
    method = profiles[-1]
    label = {"dev": "开发集", "serial": "开发集差异复测", "scale": "Scalability",
             "scale-serial": "Scalability 差异复测"}[suite]
    lines = [f"# M4.4 {label}", "",
             f"每个输入与方法独立启动进程，最多 {workers} 个进程并行。每次限时 10 秒、128 轮。"
             "累计时间包含未定输入和性质候选验证，不含进程启动、输入生成、序列化与离线复核。", "",
             "M4.3 为本轮重跑的 adaptive。Q 仅尝试后置条件并复用失败样本。both-fresh 和 M4.4 都依次尝试 Q、"
             "P ∨ Q，前者丢弃反例，后者将去重的失败样本交给 ICE。新增和丢失均相对同轮 M4.3。", ""]
    if method == "selective":
        lines[0] += "（选择性复用）"
        lines[-2] = ("M4.3 和 both-fresh 在本轮重跑，后者丢弃所有性质候选反例。selective 复用正例、负例和"
                     "前态满足入口条件的蕴含边。已知样本能排除 P ∨ Q 时省去该次尝试。新增和丢失均相对本轮 M4.3。")
    if suite in m43.REPEATS:
        lines += ["此处只重跑主实验中至少两组判定不一致的输入，不能用于估算整体证明率。", ""]
    if suite.startswith("scale"):
        lines += ["replay 为固定样本选解，不尝试性质候选，成功仅表示样本一致。"
                  "full 和 variables 分别对扩展原子数、变量数的程序进行完整证明。", ""]
    if suite == "dev":
        originals = {k for k in data if not k[2]}
        baseline = {k for k,g in data.items() if g["M4.3"]["status"] == "PROVED"}
        lines += ["| 方法 | 原版 | 改写 | 总证明 | 证明率 | 新增 | 丢失 | 累计秒数 | 查询 | 轮数 |",
                  "| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |"]
        for p in profiles:
            rows = [g[p] for g in data.values()]
            ok = {k for k, g in data.items() if g[p]["status"] == "PROVED"}
            lines.append(f"| {p} | {len(ok & originals)}/{len(originals)} | "
                         f"{len(ok - originals)}/{len(data)-len(originals)} | {len(ok)}/{len(data)} | "
                         f"{len(ok)/len(data):.2%} | {len(ok-baseline)} | {len(baseline-ok)} | "
                         f"{total(rows):.2f} | {count(rows,'queries'):,} | {count(rows,'rounds'):,} |")
        lines += ["", "## 预先选定的三个程序及其全部改写", "",
                  "| 程序 | " + " | ".join(profiles) + f" | {method} 由 Q / P ∨ Q 直接证明 |",
                  "| --- |" + " ---: |"*(len(profiles)+1)]
        for name in TARGETS:
            group = [g for k,g in data.items() if k[1] == name]
            cells = [f"{sum(g[p]['status']=='PROVED' for g in group)}/{len(group)}" for p in profiles]
            rows = [g[method] for g in group]
            lines.append(f"| {name} | " + " | ".join(cells) +
                         f" | {hits(rows,'Q')} / {hits(rows,'P_or_Q')} |")
        lines.append("")

    groups = {s: [g for k,g in data.items() if k[0] == s] for s, _, _ in data}
    lines += ["## 分组结果", "",
              "| 分组 | 方法 | 成功 | 累计秒数 | 中位 ms | 查询 | 轮数 | 线性秒数 |",
              "| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |"]
    for split, group in groups.items():
        for p in profiles:
            rows = [g[p] for g in group]
            status = "CONSISTENT" if split == "replay" else "PROVED"
            ok = sum(r["status"] == status for r in rows)
            lines.append(f"| {suite_label(split)} | {p} | {ok}/{len(rows)} | {total(rows):.3f} | "
                         f"{median(float(r['elapsed_ms']) for r in rows):.1f} | {count(rows,'queries'):,} | "
                         f"{count(rows,'rounds'):,} | {total(rows,'linear_ms'):.3f} |")
    lines += ["", "## 性质候选与回退", "",
              "直接命中的两列按输入计，回退表示尝试性质候选后继续普通搜索的输入数。"
              "复用数只计实际加入 ICE 的不同样本，同一输入内去重。性质查询包含在总查询内。", "",
              "| 分组 | 方法 | Q 命中 | P ∨ Q 命中 | 回退 | 复用数 | 性质查询 | 性质秒数 |",
              "| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |"]
    for split, group in groups.items():
        if split == "replay":
            continue
        for p in list(profiles)[1:]:
            rows = [g[p] for g in group]
            stats = [json.loads(r["properties"]) for r in rows]
            lines.append(f"| {suite_label(split)} | {p} | {hits(rows,'Q')} | {hits(rows,'P_or_Q')} | "
                         f"{sum(bool(json.loads(r['routing'])) for r in rows)} | {count(stats,'replayed')} | "
                         f"{count(stats,'queries'):,} | {total(stats):.3f} |")

    if suite == "dev":
        lines += ["", f"## 按 {method} 命中方式配对", "",
                  "每一行对相同输入求和，便于区分直接证明的节省和回退后的开销。", "",
                  "| 分组 | 输入数 | " + " | ".join(f"{p} 秒 / 查询" for p in profiles) + " |",
                  "| --- | ---: |" + " ---: |"*len(profiles)]
        for hit in ("Q", "P_or_Q", ""):
            group = [g for g in data.values() if json.loads(g[method]["properties"])["hit"] == hit]
            cells = []
            for p in profiles:
                rows = [g[p] for g in group]
                cells.append(f"{total(rows):.2f} / {count(rows,'queries'):,}")
            lines.append(f"| {hit or '未直接命中'} | {len(group)} | " + " | ".join(cells) + " |")
    if suite == "scale":
        lines += ["", "## 各宽度的完整求解", "", "每格给出 5 个输入的耗时中位数（毫秒）。", "",
                  "| 分组 | 宽度 | " + " | ".join(profiles) + " |", "| --- | ---: |" + " ---: |"*len(profiles)]
        for split, width in dict.fromkeys(k[:2] for k in data if k[0] != "replay"):
            group = [g for k,g in data.items() if k[:2] == (split,width)]
            cells = [f"{median(float(g[p]['elapsed_ms']) for g in group):.2f}" for p in profiles]
            lines.append(f"| {split} | {width} | " + " | ".join(cells) + " |")

    changes = [(k,g) for k,g in data.items()
               if suite in m43.REPEATS or len({r["status"] for r in g.values()}) > 1]
    if not changes:
        return "\n".join([*lines, "", "所有配置的逐输入判定一致。", ""])
    lines += ["", "## 判定差异与复测", "", "每格给出判定或停机原因及轮数。串行复测列出所有复测输入。", "",
              "| 分组 | 程序或宽度 | 系数或参数 | " + " | ".join(profiles) + " |",
              "| --- | --- | ---: |" + " --- |"*len(profiles)]
    for (split, case, k), g in changes:
        cells = [f"{g[p]['stop'] or g[p]['status']} / {g[p]['rounds']}" for p in profiles]
        lines.append(f"| {suite_label(split)} | {case} | {k or '原版'} | " + " | ".join(cells) + " |")
    return "\n".join(lines) + "\n"


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--results", type=Path, default=m44.OUTPUT)
    parser.add_argument("--output-dir", type=Path, default=m44.OUTPUT)
    parser.add_argument("--suite", choices=m43.SUITES, default="dev")
    parser.add_argument("--followup", action="store_true")
    args = parser.parse_args()
    if args.followup:
        args.results /= "followup"
        args.output_dir /= "followup"
    if args.suite in m43.REPEATS and not m44.experiment(args.suite, args.results, args.followup)[1]:
        parser.exit(0, "No disagreements to rerun.\n")
    data, report = audit(args.results, args.suite, args.followup)
    out = args.output_dir / args.suite
    dump(out / "audit.json", report)
    (out / "comparison.md").write_text(summary(data, report["workers"], args.suite), encoding="utf-8")
    print(report)
