"""Audit development-only trajectories and render matched comparisons."""

import argparse
from collections import Counter, defaultdict
import csv
import gzip
from itertools import combinations
import json
from pathlib import Path
from statistics import median

from . import chc_search_traces as run, chc_search_frontier as frontier, chc_report as old
from . import chc_baseline as base, pinned, chc26
from .chc_search_metrics import diff, metrics, trajectory, steps

STREAMS = ("runs", "controls", "frontier")
SOLVED = ("PROVED", "VIOLATED")


def population():
    csv.field_size_limit(4 << 20)
    meta = old.inventory()
    refs = {r["sha256"]: r["label"] for r in old.read_table(old.ARCHIVE/"references.csv", old.REFERENCES)}
    external = old.check_matrix(meta, old.read_table(old.ARCHIVE/"results.csv", old.FIELDS))
    with (run.PRIOR/"comparison.csv").open() as f:
        table = {r["sha256"]: r for r in csv.DictReader(f)}
    if table.keys() != meta.keys() or refs.keys() != meta.keys():
        raise ValueError("incompatible development inventory")
    for h, r in table.items():
        if r["input"] != meta[h]["input"]:
            raise ValueError("input mismatch")
        r.update(label=refs[h], **{k:meta[h][k] for k in ("relations","max_arity","rules")})
        r.update({m:v["status"] for m,v in external[h].items() if m != "quadratic"})
    return table


def validate(table, rows, controls, scan):
    ids = sorted(h for h,r in table.items() if run.fluctuates(r))
    expected = [(mode, t, h, cap) for mode,t,jobs in run.schedule(ids) for h, cap in jobs]
    if [(r["mode"], r["trial"], r["sha256"], r["prefix"]) for r in rows] != expected:
        raise ValueError("incomplete or changed schedule")
    by_prefix = {h[:8]:h for h in ids}
    keys = {(mode, i, by_prefix["f1529bb0" if mode=="continue" else "297dc4b9"])
            for mode in ("single","shared","continue") for i in range(1,13)}
    if len(controls) != len(keys) or {(r["mode"],r["trial"],r["sha256"]) for r in controls} != keys:
        raise ValueError("missing control")
    for i in (0,6):
        for mode, freq in (("single",[1]*6),("shared",[2]*3),("continue",[6])):
            counts = Counter(r["cpu"] for r in controls if r["mode"] == mode and i < r["trial"] <= i+6)
            if sorted(counts.values()) != freq or (-1 in counts) != (mode == "continue"):
                raise ValueError("incorrect placement")
    if [r["sha256"] for r in scan] != sorted(frontier.unresolved()):
        raise ValueError("wrong timeout cohort")
    for row in rows + controls + scan:
        h = row["sha256"]
        if h not in table or row["status"] not in (*SOLVED, "TIMEOUT", "UNKNOWN"):
            raise ValueError("invalid diagnosis")
        if not 0 < row["elapsed_ms"] <= base.LIMIT_MS:
            raise ValueError("invalid budget")
        if row["status"] == "TIMEOUT" and row["elapsed_ms"] != base.LIMIT_MS:
            raise ValueError("invalid timeout")
        if row["status"] in SOLVED:
            if not row.get("certificate") or old.LABELS[table[h]["label"]] not in (None,row["status"]):
                raise ValueError("missing or conflicting decision")
        elif row.get("certificate"):
            raise ValueError("unverified certificate")
        times = [e["ms"] for e in row.get("events",[]) if "ms" in e]
        if times != sorted(times):
            raise ValueError("reversed clock")


def replay(rows):
    from .chc_ranked_report import replay_one
    by_id = defaultdict(list)
    for row in rows:
        if row["status"] in SOLVED:
            by_id[row["sha256"]].append((False, row))
    raw = dict(chc26.load_dev())
    with pinned.package(commit=run.A_COMMIT, source_sha256=run.A_SOURCE) as pkg:
        n = sum(replay_one((h, raw[h], group), package=pkg)[0] for h,group in by_id.items())
    print("Replayed on original development rules:", n)


def trials(table, rows):
    for row in rows:
        h = row["sha256"]
        plain = row["mode"] == "plain"
        yield dict(sha256=h, input=table[h]["input"], mode=row["mode"], trial=row["trial"],
                   prefix=row.get("prefix",""), cpu=row.get("cpu",""), **metrics(row),
                   **{k:"" if plain else v for k,v in trajectory(row).items()})


def comparisons(table, rows):
    for h, r in table.items():
        for mode in ("trace","fixed"):
            group = [row for row in rows if row["sha256"] == h and row["mode"] == mode]
            for a,b in combinations(group, 2):
                yield dict(sha256=h, input=r["input"], mode=mode, trial1=a["trial"], trial2=b["trial"],
                           cap1=a["prefix"], cap2=b["prefix"], status1=a["status"], status2=b["status"],
                           **diff(a,b))


def remaining(table, scan):
    for row in scan:
        h = row["sha256"]
        origin = table[h]
        yield dict(sha256=h, **{k:origin[k] for k in ("input","family","group","shape","relations","max_arity",
                   "rules","label","spacer","golem","ice-dt")}, original=origin[run.A], **metrics(row))


def solved(group):
    return sum(r["status"] == "PROVED" for r in group)


def span(vals):
    return str(min(vals)) if min(vals) == max(vals) else f"{min(vals)}–{max(vals)}"


def exclusive(table):
    for h,r in table.items():
        if r[run.A] == "PROVED" and all(r[m] not in SOLVED for m in ("spacer","golem","ice-dt")):
            yield dict(sha256=h, **{k:r[k] for k in ("input","family","group","shape","label","spacer",
                       "golem","ice-dt",run.A+"_phase",run.A+"_elapsed_ms")})


def extensions(rows, controls):
    original = [r for r in rows if r["mode"] == "trace" and r["sha256"].startswith("f1529bb0")]
    for row in controls:
        if row["mode"] != "continue":
            continue
        path = steps(row)
        hits = [str(r["trial"]) for r in original if len(steps(r)) == 384 and steps(r) == path[:384]]
        yield dict(trial=row["trial"], status=row["status"], continued=int(any(
                   e["stage"]=="continue" for e in row["events"])), mask_steps=len(path),
                   matched_384=" ".join(hits), wall_ms=row["elapsed_ms"])


def report(table, data, rest):
    lines = ["# 冻结 A 的开发集搜索轨迹", "",
             "[诊断与建议](NOTES.md) · [逐次数据](trials.csv) · [首次分歧](divergence.csv) · [全部未决](unresolved.csv)",
             "", "冻结 `c9f41ef`，每次 10 秒、1 GiB。诊断不替代原有 805 项主测。所有计数限开发集。", "",
             "## 波动集", "", "从上次四版主测判定不同或三次复测未全解决的程序中选取。各列只计 PROVED。"
             "路径比较去掉时间、仿射预处理和原图复核，保留候选结构指纹和返回的样本。", "",
             "| 程序 | 无探针 /4 | 带探针 /10 | 串行 /2 | 首段 ICE 轮数（含重试） | 位置或上下文轮数 | 路径数 | 带探针墙钟中位 ms |",
             "| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |"]
    for h,r in table.items():
        if not run.fluctuates(r):
            continue
        def group(m):
            return [v for v in data if v["sha256"]==h and v["mode"]==m]
        traced, serial = group("trace"), group("serial")
        first = span([v["ice_rounds"] for v in traced])
        last = span([v["mask_rounds"] or v["context_rounds"] for v in traced])
        paths = len({v["path_fp"] for v in traced})
        lines.append(f'| `{r["family"]}` | {solved(group("plain"))} | {solved(traced)} | '
                     f'{solved(serial) if serial else "—"} | {first} | {last} | {paths} | '
                     f'{median(v["wall_ms"] for v in traced):.1f} |')
    lines += ["", "## 干预对照", "",
              "fixed 仅限制首段 ICE 的轮数。single 与 shared 分别在 6 和 3 个逻辑 CPU 上运行 6 个进程。"
              "continue 在 384 轮后尝试继续原位置合取学习器，最多 512 轮。所有组都保持原总时限。", "",
              "| 程序 | 条件 | 获证 / 次数 | 首段实际轮数 | 历史数 | 路径数 | 位置或上下文轮数 |",
              "| --- | --- | ---: | ---: | ---: | ---: | ---: |"]
    groups = defaultdict(list)
    for v in data:
        if v["mode"] not in ("trace","plain","serial"):
            groups[v["sha256"], v["mode"], v["prefix"]].append(v)
    for (h,m,c), group in sorted(groups.items()):
        first = span([v["ice_rounds"] for v in group])
        last = span([v["mask_rounds"] or v["context_rounds"] for v in group])
        lines.append(f'| {table[h]["family"]} | {m} {c} | {solved(group)}/{len(group)} | {first} | '
                     f'{len({v["history_fp"] for v in group})} | {len({v["path_fp"] for v in group})} | {last} |')
    lines += ["", "## A 主测全部超时项", "",
              "先按 A 的结果选取，再关联参考标签和原有外部结果。安全参考包括 sat、sat_validated 和 expected_true。"
              "最后一列只统计两者均未证明且有安全参考的程序。", "",
              "| 结构 | 数量 | 安全参考 | 错误参考 | 无有效标签 | Spacer 或 Golem 证明 | 其余有安全参考 |",
              "| --- | ---: | ---: | ---: | ---: | ---: | ---: |"]
    for shape in ("mixed","multi","integer","合计"):
        rows = [r for r in rest if shape in ("合计",r["shape"])]
        labels = Counter(old.LABELS[r["label"]] for r in rows)
        native = [r for r in rows if "PROVED" in (r["spacer"], r["golem"])]
        others = labels["PROVED"] - sum(old.LABELS[r["label"]]=="PROVED" for r in native)
        lines.append(f'| {shape} | {len(rows)} | {labels["PROVED"]} | {labels["VIOLATED"]} | '
                     f'{labels[None]} | {len(native)} | {others} |')
    lines += ["", "### 单次诊断的阶段结果", "",
              "优先列出这次得到确定结论的输入。其余记录上下文或位置阶段的停止现象。"
              "unsafe-abstraction 表示放宽后的抽象覆盖了坏状态，不能推出实际可达。other 含未进入两阶段的输入。", "",
              "| 观察 | 数量 | mixed | multi | integer | 外部两者未证明且有安全参考 |",
              "| --- | ---: | ---: | ---: | ---: | ---: |"]
    for category, n in Counter(r["category"] for r in rest).most_common():
        rows = [r for r in rest if r["category"] == category]
        counts = Counter(r["shape"] for r in rows)
        others = sum("PROVED" not in (r["spacer"], r["golem"]) and old.LABELS[r["label"]]=="PROVED"
                     for r in rows)
        lines.append(f'| {category} | {n} | {counts["mixed"]} | {counts["multi"]} | {counts["integer"]} | {others} |')
    more = [v for v in data if v["mode"]=="continue" and v["continue_left"] != ""]
    own = list(exclusive(table))
    lines += ["", f"在 [HOLA/03 续跑对照](continuations.csv) 中，{len(more)} 次实际越过 384 轮，"
              f"其中 {solved(more)} 次获证。其余运行在触发续跑前结束。", "",
              f"原主测中 A 有 [另外 {len(own)} 个证明](exclusive.csv) 在同一开发集既有的 Spacer、Golem、ICE-DT 表中均未得到确定判定。"
              "这些结果来自不同批次的同限时实验，只反映覆盖互补性。"]
    return "\n".join(lines)+"\n"


def digest(root):
    names = ["settings.json", *(n+".jsonl.gz" for n in STREAMS), "trials.csv",
             "divergence.csv","unresolved.csv","continuations.csv","exclusive.csv","RESULTS.md"]
    return "".join(f"{base.sha(root / name)}  {name}\n" for name in names)


def analysis(root, source=None, check=False):
    cfg = json.loads(((source or root)/"settings.json").read_text())
    if (cfg["commit"] != run.A_COMMIT or cfg["solver_sha256"] != run.A_SOURCE or cfg["method"] != run.A
            or cfg["timeout_ms"] != base.LIMIT_MS or cfg["address_space"] != base.LIMIT_AS
            or cfg["comparison"] != base.sha(run.PRIOR/"comparison.csv")):
        raise ValueError("wrong diagnostic settings")
    if source:
        if root.exists() and any(root.iterdir()):
            raise ValueError("choose a fresh report directory")
        root.mkdir(parents=True,exist_ok=True)
        files = {"runner":Path(run.__file__), "probe":run.PROBE, "worker":Path(run.chc_layers.__file__)}
        if any(cfg[k] != base.sha(path) for k,path in files.items()):
            raise ValueError("diagnostic code changed")
        cfg.update(controls=base.sha(Path(__file__).with_name("chc_search_controls.py")),
                   frontier=base.sha(Path(frontier.__file__)))
        (root/"settings.json").write_text(json.dumps(cfg, indent=2)+"\n")
        for name in STREAMS:
            raw = (source/(name+".jsonl")).read_bytes()
            (root/(name+".jsonl.gz")).write_bytes(gzip.compress(raw, mtime=0))
    elif digest(root) != (root/"SHA256SUMS").read_text():
        raise ValueError("archive digest mismatch")
    table = population()
    def load(name):
        with gzip.open(root/(name+".jsonl.gz"),"rt") as f:
            return list(map(json.loads,f))
    rows, controls, scan = map(load, STREAMS)
    validate(table, rows, controls, scan)
    data = list(trials(table, rows + controls))
    rest = list(remaining(table,scan))
    outputs = {"RESULTS.md":report(table,data,rest)}
    for name, items in (("trials",data),("divergence",list(comparisons(table,rows))),("unresolved",rest),
                        ("continuations",list(extensions(rows,controls))),("exclusive",list(exclusive(table)))):
        outputs[name+".csv"] = old.csv_text(tuple(items[0]),items)
    for name, content in outputs.items():
        if source:
            (root/name).write_text(content,encoding="utf-8")
        elif (root/name).read_text(encoding="utf-8") != content:
            raise ValueError("cannot reproduce "+name)
    if source:
        (root/"SHA256SUMS").write_text(digest(root))
    all_rows = rows + controls + scan
    print(len(all_rows),"diagnostics",dict(Counter(r["status"] for r in all_rows)))
    if check:
        replay(all_rows)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--from-run", type=Path)
    parser.add_argument("--archive", type=Path, default=run.ARCHIVE)
    parser.add_argument("--replay", action="store_true")
    args = parser.parse_args()
    analysis(args.archive, args.from_run, args.replay)
