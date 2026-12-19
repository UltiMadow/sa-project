"""Regenerate the development provenance tables or independently repeat path checks."""

import argparse
import csv
from hashlib import sha256
import io
from pathlib import Path
from statistics import median
import tempfile

from . import chc_paths as data
from .chc_strong_details import collision

NAMES = {"same-point":"支持点重合", "unseparated":"未分开", "threshold":"阈值",
         "axis":"整数轴", "split":"布尔加差分", "bit":"布尔位"}
MODES = {"natural":"自然", "controlled":"受控"}
CASES = {"absent":"无候选", "unknown":"超时", "bounded":"界内未反驳", "rejected":"被反驳"}
RAW = tuple(m+suffix+".jsonl" for m in MODES for suffix in ("","-checks"))


def record(mode, info, hit, row, checked):
    fields = dict(sha256=row["sha256"], input=info["input"], group=info["group"], mode=mode,
                  original=info["collision_separation"], stop=row["stop"], capture_ms=row["capture_ms"],
                  result=checked["result"])
    if row["stop"] != "collision":
        if checked["result"] != "no-hit":
            raise ValueError("path without collision")
        return fields
    log = row["log"]
    actual = data.projection(log)
    path = checked["path"]
    if not path or path[-1]["demand"] != actual["bad"]:
        raise ValueError("wrong end of path")
    stop = len(log["events"])+1
    for link in reversed(path):
        n = link["event"]
        if not 1 <= n < stop or link["used_at"] != stop:
            raise ValueError("non-causal admission")
        kind, index, before, point, changed = log["events"][n-1]
        if not changed or (kind,index,point) != (link["kind"],link["index"],link["point"]):
            raise ValueError("wrong admission")
        if stop <= len(log["events"]) and log["events"][stop-1][2] != link["demand"]:
            raise ValueError("wrong predecessor")
        stop = n
    if before is not None:
        raise ValueError("path missing initialization")

    fields.update(bad_match=actual["bad"]==hit["bad"], projection_match=actual==hit,
                  observed=collision(actual)["separation"], events=len(log["events"]),
                  depth=len(path)-1, ms=checked["ms"], queries=checked["queries"])
    if checked["result"] != "spurious":
        return fields
    loss = checked["loss"]
    if not 0 <= loss <= checked["blocked_at"] < len(path) or not checked["cube"]:
        raise ValueError("invalid prefix conflict")
    first = path[loss]
    probe = checked["probe"]
    fields.update(blocked=checked["blocked"], blocked_at=checked["blocked_at"],
                  loss=loss, loss_event=first["event"], loss_op=first["op"], loss_kind=first["kind"],
                  loss_fit=first["separation"], loss_rule=first["example"],
                  loss_single=probe["single"], loss_hull=probe["hull"],
                  cube=" & ".join(f"x{i}={v}" for i,v in checked["cube"]),
                  alternate=None if probe["reachable"] is None else bool(probe["reachable"]))
    f = probe["frontier"]
    if f:
        d = f["depth"]
        link = path[d]
        if d != loss+len(probe["alternative"]) or any(
                not ds or not all(0<=v<=i for v in ds)
                for i,ds in enumerate(probe["alternative"],loss)):
            raise ValueError("inconsistent reachability check")
        trial = f["challenge"]
        if bool(f["pair_use"]) != (trial["result"]!="absent"):
            raise ValueError("pair check mismatch")
        fields.update(frontier=d, event=link["event"], used_at=link["used_at"], source=link["kind"],
                      operation=link["op"], single=f["single"], hull=f["hull"],
                      fit=link["separation"], rule=link["example"], pair=f["pair"],
                      pair_use=f["pair_use"], pair_end=f["pair_end"],
                      trial=trial["result"], rejected_at=trial.get("depth"))
    return fields


def records(folder):
    selected,hits = data.targets()
    plans = data.plans()
    rows = []
    for mode in MODES:
        captured = data.read(folder/(mode+".jsonl"))
        checks = data.read(folder/(mode+"-checks.jsonl"))
        for h in sorted(selected):
            if mode=="controlled" and captured[h]["plan"] != list(map(list,plans[h])):
                raise ValueError("wrong controlled ICE schedule")
            rows.append(record(mode,selected[h],hits[h],captured[h],checks[h]))
    return rows


def csv_table(rows):
    out = io.StringIO()
    writer = csv.DictWriter(out, list(dict.fromkeys(k for r in rows for k in r)), lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)
    return out.getvalue()


def markdown(rows):
    lines = ["# 布尔上下文抽象路径诊断", "",
             "[算法与案例](NOTES.md) · [两组逐项表](paths.csv) · [自然运行记录](natural.jsonl) · "
             "[路径核验记录](natural-checks.jsonl)", "",
             "分组固定为 M10.1 的开发输入。重合指当时坏点与某个支持点的完整取值相同。两组使用同一批程序。",
             "", "| 采样 | 范围 | 输入 | 出现坏点 | 同一坏点 | 全部观测吻合 | 不可行 | 可行 | 核验未知 |",
             "| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |"]
    groups = []
    for m,name in MODES.items():
        for title in ("全部","重合","其他"):
            group = [r for r in rows if r["mode"]==m and
                     (title=="全部" or (title=="重合")== (r["original"]=="same-point"))]
            groups.append((name,title,group))
            count = lambda k,x: sum(r.get(k)==x for r in group)
            lines.append(f"| {name} | {title} | {len(group)} | {count('stop','collision')} | "
                         f"{count('bad_match',True)} | {count('projection_match',True)} | "
                         f"{count('result','spurious')} | {count('result','feasible')} | {count('result','unknown')} |")
    lines += ["", "全部观测吻合要求坏点、同键去重支持点、布尔投影、数值轴和切点全部一致。旧记录没有保存完整的加入顺序。",
              "", "## 从前缀冲突到有界可达性", "",
              "| 采样 | 范围 | 首次冲突为合并 | 另一路可达 | 找到界内不可达点 | 需多点合并 | 单点已覆盖 | 能拟合析取 | 被真实执行反驳 | 界内未反驳 |",
              "| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |"]
    for name,title,group in groups:
        count = lambda k,x: sum(r.get(k)==x for r in group)
        lines.append(f"| {name} | {title} | {count('loss_op','join')} | {count('alternate',True)} | "
                     f"{sum('frontier' in r for r in group)} | {count('single',False)} | {count('single',True)} | "
                     f"{sum(bool(r.get('pair_use')) for r in group)} | {count('trial','rejected')} | {count('trial','bounded')} |")
    lines += ["", "右侧各列以不限制历史区域时首次在对应深度内不可达的需求点为准。每题测试使用时样本上拟合的第一条二元析取。"
              "有界检查未发现反例仍须做归纳核验。", "", "## 路径核验开销", "",
              "| 采样 | 加入记录数 | 核验路径 | Z3 查询 | 总秒数 | 中位毫秒 | 最大毫秒 |",
              "| --- | ---: | ---: | ---: | ---: | ---: | ---: |"]
    for name,title,group in groups:
        if title!="全部":
            continue
        times = [r["ms"] for r in group if "ms" in r]
        if times:
            lines.append(f"| {name} | {sum(r.get('events',0) for r in group)} | {len(times)} | "
                         f"{sum(r.get('queries',0) for r in group)} | {sum(times)/1000:.3f} | "
                         f"{median(times):.2f} | {max(times):.2f} |")
    lines += ["", "含加入记录和局部见证核验、历史路径展开、冲突定位。采样、前端导入和附加探针单独运行。",
              "", "## 自然运行明细", "",
              "深度从 0 起。D 为路径长度，L 为首个不符合历史前缀的需求，B 为拿掉区域限制后首个界内不可达的需求，"
              "F 为首次不可行的区域前缀或出口检查。B 与 F 约束不同。事件号对应原始记录中的加入顺序，从 1 起。"]
    for title,group in (("支持点重合",groups[1][2]),("其余输入",groups[2][2])):
        lines += ["", f"### {title}", "",
                  "| 输入 | 原分类 | 同坏点 | D | L | B | F | B 事件 | B 覆盖来源 | B 处拟合条件 | 界内检查 |",
                  "| --- | --- | --- | ---: | ---: | ---: | --- | ---: | --- | --- | --- |"]
        for r in sorted(group,key=lambda q:q["input"]):
            name = Path(r["input"]).name.removesuffix("_000.smt2")
            if "frontier" not in r:
                lines.append(f"| {name} | {NAMES[r['original']]} | — | — | — | — | — | — | — | — | {r['result']} |")
                continue
            test = CASES[r["trial"]]
            if r["rejected_at"] is not None:
                test += f"@{r['rejected_at']}"
            why = "单点" if r["single"] else "合并"
            rule = r["pair_use"] or r["rule"] or "—"
            end = "出口" if r["blocked"]=="exit" else str(r["blocked_at"])
            lines.append(f"| {name} | {NAMES[r['original']]} | {'是' if r['bad_match'] else '否'} | {r['depth']} | "
                         f"{r['loss']} | {r['frontier']} | {end} | {r['event']} | {why} | `{rule}` | {test} |")
    lines += ["", "无候选表示现有切点无法拟合二元析取。此时条件列展示首次覆盖时的其他分离线索，未对该线索做析取检查。"]
    return "\n".join(lines)+"\n"


def build(folder, *, write=False):
    rows = records(folder)
    outputs = {"paths.csv":csv_table(rows), "RESULTS.md":markdown(rows)}
    for name, contents in outputs.items():
        if write:
            (folder/name).write_text(contents)
        elif (folder/name).read_text()!=contents:
            raise ValueError("inconsistent table "+name)
    manifest = "".join(f"{sha256((folder/name).read_bytes()).hexdigest()}  {name}\n"
                       for name in (*RAW, *outputs))
    if write:
        (folder/"SHA256SUMS").write_text(manifest)
    elif (folder/"SHA256SUMS").read_text()!=manifest:
        raise ValueError("provenance archive has changed")
    print("Verified",len(rows),"development observations")
    return rows


def recheck(folder, workers):
    from .chc_path_replay import replay
    inputs = data.dev()
    for name in MODES:
        logs = data.read(folder/(name+".jsonl"))
        expected = data.read(folder/(name+"-checks.jsonl"))
        tasks = [(h,inputs[h],logs[h]) for h in sorted(inputs)]
        with tempfile.TemporaryDirectory(prefix="chc-path-check-") as tmp:
            file = Path(tmp)/"checks.jsonl"
            data.save(file, data.parallel(replay, tasks, workers))
            got = data.read(file)
        for h in expected:
            for record in (got[h],expected[h]):
                record.pop("ms",None)
            if got[h]!=expected[h]:
                raise ValueError(f"replay mismatch {name} {h}")
        print("Rechecked",len(got),name,"records")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--folder",type=Path,default=data.ARCHIVE)
    parser.add_argument("--write",action="store_true")
    parser.add_argument("--workers",type=int,default=0,help="also replay the original development CHCs")
    args = parser.parse_args()
    build(args.folder,write=args.write)
    if args.workers:
        recheck(args.folder, args.workers)
