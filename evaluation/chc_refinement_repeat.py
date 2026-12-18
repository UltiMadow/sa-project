"""A full, separately archived repeat of progress-or. Never splice runs."""

import argparse
import json
import shutil
from concurrent.futures import ProcessPoolExecutor
from functools import partial
from multiprocessing import get_context
from pathlib import Path
from statistics import median

from . import chc_refinement_report as study
from .chc_refinement_report import AB, ARCH, C, D, bench, base, old, run, stage
from .chc_layers_report import line, delta, solved
from .chc_ranked_report import replay_one

REPEAT = "progress-repeat"
METHODS = (ARCH,AB,C,D,REPEAT)
NAMES = {**study.NAMES, D:"C+D 首轮", REPEAT:"C+D 整轮复跑"}
RAW = (D+".csv",D+".json")
FILES = (*RAW,"checks.csv","comparison.csv","RESULTS.md")
FIELDS = ("sha256","input","shape","family",
          *(m+k for m in METHODS for k in ("","_ms","_import_ms","_phase","_queries")),
          *(m+"_repeat" for m in run.METHODS))


def load(parent, root):
    if study.manifest(parent) != (parent/"SHA256SUMS").read_text():
        raise ValueError("main archive changed")
    cfg, info, data, prior, gap, _ = study.load(parent)
    if json.loads((root/(D+".json")).read_text()) != cfg[D]:
        raise ValueError("repeat requires identical sources, settings and worker count")
    data[REPEAT] = study.check_rows(info,D,old.read_table(root/(D+".csv"),bench.FIELDS))
    if list(data[REPEAT]) != sorted(info):
        raise ValueError("reordered inputs")
    _, _, external = old.load(old.ARCHIVE)
    refs = {r["sha256"]: r["label"] for r in old.read_table(old.ARCHIVE/"references.csv",old.REFERENCES)}
    checks = list(old.read_table(parent/"checks.csv",study.EXTRA))
    trials = study.validate(data,prior,checks)
    for h in info:
        if old.conflicts({**external[h],**{m:data[m][h] for m in METHODS}},refs[h]):
            raise ValueError("repeat conflict")
    return info,data,gap,trials,external,cfg


def additional(data, trials):
    """Only recheck changes not already in the initial 3 x 3 paired cohort."""
    ids = {h for h,r in data[REPEAT].items() if (AB,h) not in trials and data[D][h]["status"] != r["status"]}
    return {m: {h:data[REPEAT if m==D else m][h] for h in ids} for m in study.ALL}


def rows(info,data,trials):
    for h in sorted(info):
        row = {k:info[h][k] for k in FIELDS[:4]}
        for m in METHODS:
            r = data[m][h]
            row[m] = r["status"]
            for k in ("elapsed_ms","import_ms","queries"):
                row[m+"_"+("ms" if k=="elapsed_ms" else k)] = r[k]
            row[m+"_phase"] = stage(r)
        for m in run.METHODS:
            row[m+"_repeat"] = sum(map(old.decision,trials[m,h])) if (m,h) in trials else ""
        yield row


def render(info,data,gap,trials,external):
    ordered = sorted(info)
    lost = solved(data[AB])-solved(data[D])
    positions = [i for i,h in enumerate(ordered,1) if h in lost]
    missing = sum(not data[D][h]["import_ms"] for h in lost)
    recovered = sum(sum(map(old.decision,trials[D,h]))==study.TRIALS for h in lost)
    out = ["# CHC-COMP 2026 LIA-Lin 开发集的整轮复跑", "",
           "[首次评测与三轮稳定性复测](../RESULTS.md) · [805 项对照](comparison.csv) · [复跑原始证据](progress-or.csv)", "",
           "在首轮出现集中超时后，另行完整复跑 C+D，保留首次结果。"
           "两次配置、源码摘要、805 个匿名开发输入、顺序、并发数、10 秒与 1 GiB 限制均相同。"
           "A+B 与 C 沿用首轮结果。没有按输入择优，也未运行最终留出集。", ""]
    if positions:
        out += [f"首轮 C+D 相对同批 A+B 的 {len(lost)} 项回退全部落在按摘要排序的第 {min(positions)} 至 "
                f"{max(positions)} 项，其中 {missing} 项缺少导入完成记录。"
                f"在独立的三轮配对复测中，有 {recovered} 项三次均恢复。"
                f"本次完整复跑恢复 {len(lost & solved(data[REPEAT]))}/{len(lost)}。"
                "记录显示时间异常集中，无法仅凭这些数据确定外部原因。", ""]
    out += ["## 全量结果", "",
            "| 方法 | 证明 | 检出 | 解决 | 解决率 | 超时 | 其他未决 | 累计秒 | 平均 ms | PAR-2 ms | 外部证明差集 |",
            "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|"]
    stats = {m: old.measure(list(data[m].values())) for m in METHODS}
    for m in METHODS:
        s = stats[m]
        out.append(line(NAMES[m],s["counts"]["PROVED"],s["counts"]["VIOLATED"],s["solved"],
                        old.rate(s["solved"],len(info)),s["counts"]["TIMEOUT"],
                        len(info)-s["solved"]-s["counts"]["TIMEOUT"],f"{s['elapsed']:.2f}",
                        f"{s['mean']:.1f}",f"{s['par2']:.1f}",len(study.native.select_gap(data[m],external))))
    out += ["","| 对照 | 保留证明 | 新证明 | 丢证明 | 保留检出 | 新检出 | 丢检出 | 总耗时变化 |",
            "|---|---:|---:|---:|---:|---:|---:|---:|"]
    for a,b in ((AB,C),(AB,D),(AB,REPEAT),(ARCH,REPEAT),(C,REPEAT),(D,REPEAT)):
        out.append(line(NAMES[a]+" → "+NAMES[b], *delta(data[a],data[b],"PROVED"),
                        *delta(data[a],data[b],"VIOLATED"),
                        f"{100*(stats[b]['elapsed']/stats[a]['elapsed']-1):+.2f}%"))
    out += ["","## 同批 A+B、C 与 C+D 整轮复跑共同解决的输入", "",
            "| 方法 | 数量 | 累计秒 | 中位 ms | 查询数 | 轮数 |",
            "|---|---:|---:|---:|---:|---:|"]
    chosen = (AB,C,REPEAT)
    common = sorted(set.intersection(*(solved(data[m]) for m in chosen)))
    for m in chosen:
        times = [float(data[m][h]["elapsed_ms"]) for h in common]
        out.append(line(NAMES[m],len(common),f"{sum(times)/1000:.2f}",f"{median(times):.1f}",
                        *(sum(int(data[m][h][k]) for h in common) for k in ("queries","rounds"))))
    out += ["", "内部查询数不含独立重放。超时缺少完整查询记录，因此仅统计共同解决项。", "",
            "## 稳定性和增益来源", "",
            "| 方法 | 对同批 A+B 新证明 | 其中通过布尔分组 | 新证明中 A+B 复测 0/3 且新版 3/3 | 恢复历史 83 项差集 |",
            "|---|---:|---:|---:|---:|"]
    for m in (C,D,REPEAT):
        profile = D if m == REPEAT else m
        gains = solved(data[m],"PROVED")-solved(data[AB],"PROVED")
        stable = sum((AB,h) in trials and not any(map(old.decision,trials[AB,h]))
                     and all(map(old.decision,trials[profile,h])) for h in gains)
        out.append(line(NAMES[m],len(gains),sum(stage(data[m][h])=="contexts" for h in gains),
                        stable,len(solved(data[m],"PROVED") & gap.keys())))
    out += ["", "首次观察项沿用首次配对复测。整轮复跑出现的其他变化项也单独执行三轮配对复测，详见 [补充记录](checks.csv)。", "",
            "| 相对 A+B 或 C 发生变化的输入 | 同批 A+B | C | C+D 复跑 | 复跑阶段 | A+B 复测 | C 复测 | C+D 复测 |",
            "|---|---|---|---|---|---:|---:|---:|"]
    for h in sorted(info,key=lambda h:info[h]["input"]):
        if len({data[m][h]["status"] for m in chosen}) > 1:
            out.append(line("`"+info[h]["input"]+"`",*(data[m][h]["status"] for m in chosen),
                            stage(data[REPEAT][h]) or "—",
                            *(f"{sum(map(old.decision,trials[m,h]))}/3" if (m,h) in trials else "—"
                              for m in run.METHODS)))
    return "\n".join(out)+"\n"


def replay(records,extra,workers):
    def tasks():
        for h,raw in run.chc26.load_dev():
            batch = [r for r in [records[h],*(q for q in extra if q["sha256"]==h)] if old.decision(r)]
            if batch:
                yield h,raw,[(False,r) for r in batch]
    with run.snapshot(AB) as package, ProcessPoolExecutor(workers,mp_context=get_context("spawn")) as pool:
        count = sum(n for n,_ in pool.map(partial(replay_one,package=package),tasks()))
    if count != len(solved(records))+sum(map(old.decision,extra)):
        raise ValueError("incomplete replay")
    print(f"Replayed {count} decisions on frozen A+B")


def audit(parent,source=None,workers=0):
    folder = parent/"repeat"
    inputs = load(parent,source or folder)
    info,data,_,trials,_,cfg = inputs
    subset = additional(data,trials)
    if source:
        checks = study.diagnose(cfg,subset,set()) if subset[AB] else []
        (source/"checks.csv").write_text(old.csv_text(study.EXTRA,checks))
    extra = list(old.read_table((source or folder)/"checks.csv",study.EXTRA))
    trials.update(study.validate(subset,set(),extra))
    files = {"comparison.csv":old.csv_text(FIELDS,rows(info,data,trials)),"RESULTS.md":render(*inputs[:-1])}
    if workers:
        replay(data[REPEAT],extra,workers)
    if source:
        folder.mkdir()
        for name in (*RAW,"checks.csv"):
            shutil.copyfile(source/name,folder/name)
        for name,value in files.items():
            (folder/name).write_text(value,encoding="utf-8")
    checks = "".join(f"{base.sha(folder/name)}  {name}\n" for name in FILES)
    if source:
        (folder/"SHA256SUMS").write_text(checks)
    if checks != (folder/"SHA256SUMS").read_text() or any(
            (folder/k).read_text(encoding="utf-8") != v for k,v in files.items()):
        raise ValueError("repeat archive mismatch")
    print("Verified separate 805-case repeat")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive",type=Path,default=run.ARCHIVE)
    parser.add_argument("--from-run",type=Path)
    parser.add_argument("--workers",type=int,default=8)
    parser.add_argument("--replay",action="store_true")
    args = parser.parse_args()
    audit(args.archive,args.from_run,args.workers if args.replay or args.from_run else 0)
