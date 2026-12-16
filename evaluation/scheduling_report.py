"""Recheck end-to-end decisions and rebuild the paired scheduling report."""

from __future__ import annotations

import argparse
import csv
import json
import math
from collections import Counter
from pathlib import Path
from statistics import median

from loopinv import m5, m41, scheduling
from loopinv.challenge import verify_proof
from loopinv.suites import dump
from loopinv.trace import check_trace
from . import falsification_report, guidance_report, reachability
from . import scheduling as run
from .catalog import DATASETS

TITLES = DATASETS | guidance_report.TITLES


def key(c):
    return c["suite"], c["name"], c["coefficient"]


def references(suite, cases):
    if suite == "dev":
        expected = dict(guidance_report.references())
        return {key(c): expected[c["suite"]+"/"+c["name"]] for c in cases}
    invalid = falsification_report.reference("regression")
    invalid |= {("modular", c.name, "") for c in m5.synthetic_inputs() if c.expected == "invalid"}
    if len(invalid) != 46 or not invalid.issubset(map(key, cases)):
        raise ValueError("regression labels changed")
    return {key(c): "VIOLATED" if key(c) in invalid else "PROVED" for c in cases}


def validate(loop, r, expected):
    status = r["status"]
    elapsed = float(r["elapsed_ms"])
    if not math.isfinite(elapsed) or elapsed < 0 or not r["reason"]:
        raise ValueError("invalid run time or missing reason")
    if status != expected and status not in ("UNKNOWN", "ERROR"):
        raise ValueError("contradictory decision")
    if status in ("VIOLATED", "PROVED") and elapsed > run.TOTAL_MS:
        raise ValueError("late certificate")
    if bool(r["invariant"]) != (status == "PROVED") or bool(r["trace"]) != (status == "VIOLATED"):
        raise ValueError("evidence and decision disagree")
    if status == "ERROR":
        if r["phase"] != "error" or r["queries"] or r["events"]:
            raise ValueError("invalid crash record")
        return
    phase = r["phase"]
    events = json.loads(r["events"])
    if (phase not in ("ice", "probe", "completion") or (phase == "ice") != (r["via"] == "ice")
            or r["method"] == "recover" and phase != "ice"
            or status == "PROVED" and phase != "ice"
            or not 0 <= int(r["rounds"]) <= run.verify.OPTIONS["max_rounds"]):
        raise ValueError("invalid scheduling phase")
    if len(events) > 2 or (events and r["method"] not in run.verify.LIVE_METHODS):
        raise ValueError("unexpected probe")
    for i, e in enumerate(events):
        threshold = max(scheduling.SECOND, events[0]["samples"] + scheduling.FIRST) if i else scheduling.FIRST
        extension = i == 1 and e["via"] == "none" and r["method"] == "schedule"
        if (not threshold <= e["samples"] <= int(r["samples"])
                or e["extra_ice_ms"] != (scheduling.proof_limit(run.TOTAL_MS) if extension else 0)
                or max(e["prefix"], e["suffix"]) <= 0
                or e["kind"] != ("relation" if i else "accelerate")
                or e["bound"] != (scheduling.SHORT_BOUND if i else None)
                or (e["via"] != "none") != (phase == "probe" and i == len(events)-1)
                or e["queries"] < 0 or not 0 <= e["elapsed_ms"] <= elapsed):
            raise ValueError("invalid probe event")
    if phase == "probe" and (not events or events[-1]["via"] != r["via"] or status != "VIOLATED"
                             or events[-1]["samples"] != int(r["samples"])
                             or events[-1]["elapsed_ms"] > scheduling.PROBE_MS):
        raise ValueError("invalid early exit")
    parts = ("ice", "probe", "search")
    times = [float(r[k+"_ms"]) for k in parts]
    queries = [int(r[k+"_queries"]) for k in parts]
    if (not all(math.isfinite(t) and t >= 0 for t in times) or sum(times) > elapsed+0.01
            or min(queries) < 0 or sum(queries) != int(r["queries"])
            or sum(e["queries"] for e in events) != queries[1]
            or abs(sum(e["elapsed_ms"] for e in events)-times[1]) > 0.003
            or phase != "completion" and (queries[2] or times[2])
            or not 0 <= float(r["replay_ms"]) <= elapsed+0.01):
        raise ValueError("inconsistent query or time accounting")
    if status == "PROVED":
        verify_proof(loop, r["invariant"])
    if status == "VIOLATED":
        trace = json.loads(r["trace"])
        ice_sources = ("short-trace", "ice-graph")
        if r["method"] in ("periodic", "stride", "quadratic"):
            ice_sources += ("periodic-prefix",)
        sources = {"ice": ice_sources, "graph": ("ice-graph",),
                   "accelerated": ("accelerate",), "guided": ("relation",),
                   "plain": ("bmc",), "fallback": ("bmc",)}
        if (trace["depth"] != int(r["depth"]) or trace["source"] not in sources[r["via"]]
                or phase == "probe" and events[-1]["kind"] == "accelerate" and r["via"] != "accelerated"
                or phase == "probe" and events[-1]["kind"] == "relation" and r["via"] not in ("guided", "fallback")
                or phase == "probe" and events[-1]["bound"] is not None
                and trace["depth"] > events[-1]["bound"]):
            raise ValueError("inconsistent trace provenance")
        check_trace(loop, trace)
    elif r["depth"]:
        raise ValueError("depth without a witness")


def audit(root, *, compare_piecewise=False, compare_periodic=False, compare_stride=False,
          compare_quadratic=False):
    config = json.loads((root/"config.json").read_text())
    suite = config["suite"]
    cases = list(run.inputs(suite))
    want = json.loads(json.dumps(run.settings(suite, cases, compare_piecewise=compare_piecewise,
                                              compare_periodic=compare_periodic, compare_stride=compare_stride,
                                              compare_quadratic=compare_quadratic)))
    if (any(config[k] != v for k, v in want.items()) or config["csv_sha256"] != m41.digest(root/"results.csv")):
        raise ValueError("changed results, parameters or inputs")
    csv.field_size_limit(64*1024**2)
    with (root/"results.csv").open(encoding="utf-8") as stream:
        raw = list(csv.DictReader(stream))
    rows = {((r["suite"], r["case"], r["coefficient"]), r["method"]): r for r in raw}
    expected = references(suite, cases)
    if len(raw) != len(rows) or len(expected) != len(cases):
        raise ValueError("duplicate row or input")
    pairs = []
    for c in cases:
        k = key(c)
        loop = reachability.parse(c["spec"])
        pair = dict(suite=c["suite"], case="/".join(filter(None, k)), expected=expected[k])
        for method in config["profiles"]:
            r = rows.pop((k, method))
            try:
                validate(loop, r, expected[k])
            except ValueError as exc:
                raise ValueError(f"{k} {method}: {exc}") from exc
            pair[method] = r
        pairs.append(pair)
    if rows:
        raise ValueError("unmatched result")
    return config, pairs


def metrics(pairs, method):
    rows = [p[method] for p in pairs]
    results = Counter(r["status"] for r in rows)
    times = sorted(float(r["elapsed_ms"]) for r in rows)
    events = [json.loads(r["events"]) for r in rows if r["events"]]

    def seconds(field, subset=rows):
        return round(sum(float(r[field] or 0) for r in subset)/1000, 6)

    return dict(proved=results["PROVED"], violated=results["VIOLATED"], unknown=results["UNKNOWN"],
                errors=results["ERROR"], timeouts=sum(r["status"] == "UNKNOWN" and
                    float(r["elapsed_ms"]) >= run.TOTAL_MS for r in rows),
                queries=sum(int(r["queries"] or 0) for r in rows), seconds=seconds("elapsed_ms"),
                median_ms=median(times), p95_ms=times[math.ceil(len(times)*.95)-1],
                ice_s=seconds("ice_ms"), probe_s=seconds("probe_ms"), search_s=seconds("search_ms"),
                replay_s=seconds("replay_ms"), safe_s=seconds("elapsed_ms", [
                    p[method] for p in pairs if p["expected"] == "PROVED"]),
                unsafe_s=seconds("elapsed_ms", [p[method] for p in pairs if p["expected"] == "VIOLATED"]),
                attempts=sum(len(e) for e in events), triggered=sum(bool(e) for e in events),
                extended=sum(any(t["extra_ice_ms"] for t in e) for e in events),
                extended_proved=sum(r["status"] == "PROVED" and
                                    any(t["extra_ice_ms"] for t in json.loads(r["events"])) for r in rows),
                extended_used=sum(float(r["ice_ms"] or 0) > scheduling.proof_limit(run.TOTAL_MS)
                                  and any(t["extra_ice_ms"] for t in json.loads(r["events"] or "[]")) for r in rows),
                routes=dict(Counter(r["phase"]+"/"+r["via"] for r in rows if r["status"] == "VIOLATED")))


def differences(pairs, baseline, method="schedule"):
    return {status: {direction: [p["case"] for p in pairs if p[a]["status"] == status
                                 and p[b]["status"] != status]
                     for direction, a, b in (("gained", method, baseline), ("lost", baseline, method))}
            for status in ("PROVED", "VIOLATED")}


def report(root, output):
    config, pairs = audit(root)
    profiles = config["profiles"]
    safe = sum(p["expected"] == "PROVED" for p in pairs)
    unsafe = len(pairs)-safe
    delta = {m: differences(pairs, m) for m in profiles if m != "schedule"}
    stats = {m: metrics(pairs, m) for m in profiles}
    problems = [dict(case=p["case"], method=m, reason=p[m]["reason"]) for p in pairs for m in profiles
                if p[m]["status"] == "ERROR"]
    groups = {s: {m: metrics([p for p in pairs if p["suite"] == s], m) for m in profiles}
              for s in dict.fromkeys(p["suite"] for p in pairs)}
    common = [p for p in pairs if p["accelerate"]["status"] == p["schedule"]["status"] == "PROVED"]
    same = sum(all(p["accelerate"][k] == p["schedule"][k] for k in ("invariant", "rounds", "ice_queries"))
               for p in common)
    dump(output/"audit.json", dict(safe=safe, unsafe=unsafe, stats=stats, differences=delta,
                                   common_proofs=len(common), same_proof_and_cost=same,
                                   errors=problems, groups=groups))
    title = "开发集" if config["suite"] == "dev" else "回归集"
    lines = [f"# 证明与证伪调度 · {title}", "",
             "[逐例时间与证书](results.csv) · [参数和输入摘要](config.json) · [配对差异与核验统计](audit.json)", "",
             f"{len(pairs)} 个输入，每种方法从头运行，每例共 10 秒，ICE 至多 128 轮。"
             f"独立进程，轮换派发顺序，最多 {config['workers']} 个并发任务。"
             "路径恢复允许 ICE 使用全部时间。其余模式初始证明预算为 2 秒。两种交替调度的短查询只计入总预算，"
             "仅 Verification 在第二次未命中后追加 2 秒证明时间。"
             "每份不变量重新核验三项条件，每条错误路径独立回放。", "",
             "| 方法 | 安全证明 | 错误检出 | 判定率 | 未定 | 其中达到时限 | 异常 | 查询数 | 累计秒 | 中位毫秒 | P95 毫秒 |",
             "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|"]
    for m, label in profiles.items():
        x = stats[m]
        lines.append(f"| {label} | {x['proved']}/{safe} | {x['violated']}/{unsafe} | "
                     f"{(x['proved']+x['violated'])/len(pairs):.2%} | {x['unknown']} | {x['timeouts']} | "
                     f"{x['errors']} | {x['queries']} | {x['seconds']:.2f} | {x['median_ms']:.2f} | {x['p95_ms']:.2f} |")
    lines += ["", "含未定和失败运行。时间含在线证书检查，不含解析、正常进程启动和离线重验。"
              "崩溃计入分母，使用包含进程启动的实测时间，缺失的查询数不计入求和。", "",
              "## 分组结果", "", "单元格依次为安全证明数、错误检出数。", "",
              "| 数据集 | " + " | ".join(profiles.values())+" |", "|---|"+"---:|"*len(profiles)]
    for s, group in groups.items():
        lines.append(f"| {TITLES[s]} | "+" | ".join(f"{x['proved']} / {x['violated']}" for x in group.values())+" |")
    lines += ["", "## 耗时与配对得失", "",
              "最后两列以当前行为基线，列出交替调度逐例新增与丢失的数量。安全和错误耗时按输入标签分组，包含未解决项。", "",
              "| 方法 | 安全秒 | 错误秒 | ICE 秒 | 短查询秒 | 最终补全秒 | 证明新增 / 丢失 | 检出新增 / 丢失 |",
              "|---|---:|---:|---:|---:|---:|---:|---:|"]
    for m, label in profiles.items():
        x = stats[m]
        changes = [f"{len(d['gained'])} / {len(d['lost'])}" for d in delta.get(m, {}).values()]
        lines.append(f"| {label} | {x['safe_s']:.2f} | {x['unsafe_s']:.2f} | {x['ice_s']:.2f} | "
                     f"{x['probe_s']:.2f} | {x['search_s']:.2f} | "+" | ".join(changes or ["—", "—"])+" |")
    x = stats["schedule"]
    lines += ["", f"Verification 在 {x['triggered']} 个输入上插入了 {x['attempts']} 次短查询。"
              f"{x['extended']} 个输入获准延长证明时间，其中 {x['extended_used']} 个的 ICE 实测时间超过 2 秒。"
              "各阶段秒数不含启动、快照构造等外围开销。", "",
              f"与固定加速共同证明的 {len(common)} 个输入中，有 {same} 个的不变量文本、ICE 轮数与 ICE 查询数全部相同。", "",
              "| 错误证书来源 | 数量 |", "|---|---:|"]
    stages = dict(ice="ICE", probe="短查询", completion="最终补全")
    engines = dict(ice="路径恢复", graph="反例图", accelerated="多段加速", guided="关系引导", fallback="普通 BMC")
    for route, count in sorted(x["routes"].items()):
        stage, engine = route.split("/")
        lines.append(f"| {stages[stage]} · {engines[engine]} | {count} |")
    for (case, reason), count in Counter((e["case"], e["reason"]) for e in problems).items():
        lines += ["", f"异常　{case} 有 {count} 组运行出现 {reason}。具体方法见核验统计。"]
    (output/"RESULTS.md").write_text("\n".join(lines)+"\n", encoding="utf-8")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--results", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path)
    args = parser.parse_args()
    report(args.results, args.output_dir or args.results)
