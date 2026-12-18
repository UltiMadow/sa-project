"""Guard against lost decisions and measure the four gains from dynamic refinement."""

from __future__ import annotations

import argparse
import json
import shutil
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor
from functools import partial
from multiprocessing import get_context
from pathlib import Path
from statistics import median

from . import chc_baseline as base, chc_layers as bench, chc_report as old, pinned
from . import chc_native_gap as native, chc_refinement_repeat as reference
from . import chc_reserve as run
from .chc_guarded_report import change
from .chc_layers_report import delta, line, solved
from .chc_ranked_report import replay_one
from .chc_reserve import C, D, E, METHODS, prior

ARCH = "archived"
ALL = ARCH, *METHODS
NAMES = {ARCH:"C 归档", C:"C 固定预算", D:"D 动态预算", E:"E 保留后续预算"}
TRIALS = 5
WORKERS = 8
RAW = ("settings.json","runs.csv")
FILES = (*RAW,"checks.csv","comparison.csv","RESULTS.md")
FIELDS = ("sha256","input","family","group","shape","target","prior_loss",
          *(m+k for m in ALL for k in ("","_ms","_import_ms","_phase","_queries","_rounds")),
          "proof_change","violation_change",*(m+"_repeats" for m in METHODS))


def cohorts(historical):
    """The four gains and four regressions are fixed before seeing E."""
    start, end = historical[C], historical[reference.REPEAT]
    gains = solved(end,"PROVED") - solved(start,"PROVED")
    losses = solved(start) - solved(end)
    return gains, losses


def affected(data, gains, losses):
    changes = {h for h in data[C] if len({data[m][h]["status"] for m in ALL}) != 1}
    return gains | losses | changes


def configurations(root, previous):
    cfg = json.loads((root/"settings.json").read_text())
    if set(cfg) != set(METHODS):
        raise ValueError("wrong profile set")
    workers = cfg[C]["workers"]
    common = dict(runner_sha256=base.sha(Path(run.__file__)),
                  settings_sha256=base.sha(Path(run.chc_portfolio.__file__)),
                  worker_sha256=base.sha(Path(bench.__file__)), timer_sha256=base.sha(Path(base.__file__)),
                  upstream=run.chc26.src.REVISION, dev_sha256=run.chc26.PARTITIONS["dev"],
                  z3_sha256=previous[C]["z3_sha256"], order="rotate-by-input",
                  timeout_ms=base.LIMIT_MS, address_space=base.LIMIT_AS)
    for m in METHODS:
        if cfg[m]["method"] != m or any(cfg[m][k]!=v for k,v in common.items()):
            raise ValueError("wrong method, runner, split or limit")
        if m != E and cfg[m]["solver_sha256"] != run.SOURCE:
            raise ValueError("unexpected frozen method")
        if not 1 <= workers <= cfg[m]["cpus"] or any(
                cfg[m][key] != value for key,value in cfg[C].items() if key not in ("method","solver_sha256")):
            raise ValueError("different trial settings")
    return cfg


def load(root):
    parent = prior.run.ARCHIVE
    repeat = parent/"repeat"
    expected = "".join(f"{base.sha(repeat/name)}  {name}\n" for name in reference.FILES)
    if expected != (repeat/"SHA256SUMS").read_text():
        raise ValueError("historical repeat archive changed")
    info,historical,_,_,external,previous = reference.load(parent,repeat)
    if previous[C]["solver_sha256"] != run.SOURCE or previous[D]["solver_sha256"] != run.SOURCE:
        raise ValueError("wrong archived C or D")
    gains, losses = cohorts(historical)
    if len(gains) != 4 or len(losses) != 4:
        raise ValueError("changed historical cohorts")
    cfg = configurations(root,previous)
    records = list(old.read_table(root/"runs.csv",bench.FIELDS))
    expected = [(h,m) for h,_,m in run.schedule((h,None) for h in sorted(info))]
    if [(r["sha256"],r["method"]) for r in records] != expected:
        raise ValueError("missing, duplicated or reordered inputs")
    data = {ARCH:historical[C]}
    for m in METHODS:
        data[m] = prior.check_rows(info,m,(r for r in records if r["method"]==m))
    refs = {r["sha256"]:r["label"] for r in old.read_table(old.ARCHIVE/"references.csv",old.REFERENCES)}
    for h in info:
        votes = {**external[h],**{m:data[m][h] for m in ALL}}
        if old.conflicts(votes,refs[h]):
            raise ValueError("conflicting verdicts")
        if info[h]["shape"] != "mixed" and any(data[m][h]["reason"] == prior.CONTEXT for m in METHODS):
            raise ValueError("invalid context proof")
    remaining = {m:len(native.select_gap(data[m],external)) for m in ALL}
    return cfg,info,data,gains,losses,remaining


def diagnose(cfg, data, gains, losses):
    ids = affected(data,gains,losses)
    inputs = {h:raw for h,raw in run.chc26.load_dev() if h in ids}
    rows = []
    with run.packages() as pkgs:
        for m,p in pkgs.items():
            if pinned.fingerprint(p) != cfg[m]["solver_sha256"]:
                raise ValueError("solver changed after the primary measurement")
        with ThreadPoolExecutor(min(cfg[C]["workers"],WORKERS)) as pool:
            for i in range(TRIALS):
                # Rotate both program and method order. Each trial starts clean.
                keys = sorted(ids,reverse=bool(i%2))
                jobs = []
                for j,h in enumerate(keys):
                    start = (j+i)%len(METHODS)
                    jobs.extend((h,inputs[h],m) for m in METHODS[start:]+METHODS[:start])
                print("Paired repeat", i+1, len(keys),flush=True)
                rows.extend(dict(row,trial=i+1) for row in pool.map(partial(prior.repeat,packages=pkgs),jobs))
    return rows


def validate(data, gains, losses, extra):
    ids = affected(data,gains,losses)
    if len(extra) != len(ids)*len(METHODS)*TRIALS:
        raise ValueError("incomplete paired checks")
    trials = {(m,h):[] for m in METHODS for h in ids}
    for m in METHODS:
        for i in range(1,TRIALS+1):
            batch = [r for r in extra if r["method"]==m and int(r["trial"])==i]
            for h,r in prior.check_rows(ids,m,batch).items():
                if m == C and prior.extended(r):
                    raise ValueError("unexpected C grant")
                if m == E and any(float(r[k] or 0) for k in ("pair_grant_ms","pair_extra")):
                    raise ValueError("extension during ordinary fallback")
                limits = {"context_grant_ms":2100, "location_grant_ms":1500,
                          "context_extra":192, "location_extra":192}
                if m == E and any(not 0 <= float(r[k] or 0) <= cap for k,cap in limits.items()):
                    raise ValueError("reserve exceeded")
                if r["reason"] == prior.CONTEXT and r["context_stop"] != "proved":
                    raise ValueError("missing context metadata")
                trials[m,h].append(r)
    for h in ids:
        statuses = {data[m][h]["status"] for m in ALL}
        statuses.update(r["status"] for m in METHODS for r in trials[m,h])
        if len(statuses & set(old.DECISIONS))>1:
            raise ValueError("contradictory repeat")
    return trials


def replay(data, extra, workers):
    by_id = {}
    for r in extra:
        if old.decision(r):
            by_id.setdefault(r["sha256"],[]).append(r)

    def tasks():
        for h,raw in run.chc26.load_dev():
            rows = [data[m][h] for m in METHODS if m in data and old.decision(data[m][h])] + by_id.get(h,[])
            if rows:
                yield h,raw,[(False,r) for r in rows]

    with pinned.package(commit=run.COMMIT,source_sha256=run.SOURCE) as package, \
            ProcessPoolExecutor(workers,mp_context=get_context("spawn")) as pool:
        count = sum(n for n,_ in pool.map(partial(replay_one,package=package),tasks()))
    if count != sum(len(solved(data[m])) for m in METHODS if m in data)+sum(map(old.decision,extra)):
        raise ValueError("missing replay")
    print(f"Replayed {count} proofs and traces on {run.COMMIT[:7]}",flush=True)


def comparison(info,data,gains,losses,trials):
    for h in sorted(info):
        row = {key:info[h][key] for key in FIELDS[:5]}
        row.update(target=int(h in gains), prior_loss=int(h in losses))
        for m in ALL:
            r = data[m][h]
            row.update({m:r["status"],m+"_ms":r["elapsed_ms"],m+"_import_ms":r["import_ms"],
                        m+"_phase":prior.stage(r),
                        m+"_queries":r["queries"],m+"_rounds":r["rounds"]})
        for m in METHODS:
            row[m+"_repeats"] = sum(map(old.decision,trials[m,h])) if (m,h) in trials else ""
        row.update(proof_change=change(row[C],row[E],"PROVED"),
                   violation_change=change(row[C],row[E],"VIOLATED"))
        yield row


def render(inputs, trials):
    cfg,info,data,gains,losses,remaining = inputs
    workers = cfg[C]["workers"]
    ids = affected(data,gains,losses)
    measures = {m:old.measure(list(data[m].values())) for m in ALL}
    lines = [
        "# CHC-COMP 2026 LIA-Lin 开发集 · 保留后续预算的动态调度",
        "",
        f"只用 805 个开发集唯一输入。C 和 D 取自 `{run.COMMIT[:7]}`，E 基于 C，源码指纹见 settings.json。",
        f"每项独立进程，含启动和解析，墙钟 10 秒、地址空间 1 GiB。三版共享 {workers} 个并发槽，"
        "按输入摘要排序并轮换三版的提交顺序。历史 C 仅用于检查之前获得的证明和错误路径。",
        "固定目标由上轮归档 C 与 D 的完整重跑确定，详见 [上轮复测](../refinement/repeat/RESULTS.md)。",
        "",
        "## 全集单次主测",
        "",
        line("版本","证明","检错","求解","求解率","超时","其他未决","外部证明差集","累计秒","平均 ms","PAR-2 ms"),
        line("---",*(["---:"]*10)),
    ]
    for m in ALL:
        t = measures[m]
        c = t["counts"]
        lines.append(line(NAMES[m], c["PROVED"], c["VIOLATED"], t["solved"],
                          f'{t["solved"]/len(info):.2%}', c["TIMEOUT"], len(info)-t["solved"]-c["TIMEOUT"],
                          remaining[m],f'{t["elapsed"]:.2f}', f'{t["mean"]:.1f}', f'{t["par2"]:.1f}'))
    lines += [
        "",
        "累计时间是逐任务墙钟之和。PAR-2 对每个未决计 20 秒。外部差集为归档 Spacer 或 Golem 已证明、本版未证明的输入数。",
        "",
        line("版本变化","证明保留","新增","丢失","检错保留","新增","丢失","累计秒变化","相对变化"),
        line("---",*(["---:"]*8)),
    ]
    for a,b in ((C,D),(C,E),(D,E),(ARCH,C),(ARCH,E)):
        diff = measures[b]["elapsed"]-measures[a]["elapsed"]
        lines.append(line(NAMES[a]+" → "+NAMES[b], *(v for s in old.DECISIONS for v in delta(data[a],data[b],s)),
                          f"{diff:+.2f}",f'{diff/measures[a]["elapsed"]:+.2%}'))
    common = sorted(set.intersection(*(solved(data[m]) for m in METHODS)))
    lines += [
        "",
        f"### 同批三版共同解出的 {len(common)} 个输入",
        "",
        line("版本","累计秒","其中导入秒","中位数 ms","查询数","轮数"),
        line("---",*(["---:"]*5)),
    ]
    for m in METHODS:
        rows = [data[m][h] for h in common]
        elapsed = [float(r["elapsed_ms"]) for r in rows]
        lines.append(line(NAMES[m],f"{sum(elapsed)/1000:.2f}",
                          f'{sum(float(r["import_ms"]) for r in rows)/1000:.2f}',f"{median(elapsed):.1f}",
                          *(sum(int(r[k] or 0) for r in rows) for k in ("queries","rounds"))))
    lines += [
        "",
        "查询数和轮数采用求解器返回的计数，未计入外部证书核验。各版的共同样本相同。",
        "",
        "## 稳定性复测",
        "",
        f"对固定的 4 个新增证明、4 个曾丢失的结果和四列主测判定有变化的所有输入取并集，共 {len(ids)} 项。",
        f"每项每版再独立运行 {TRIALS} 次，轮换顺序，共享 {min(workers,WORKERS)} 个并发槽，单任务限额不变。",
        "复测选中了边界样本，不能外推到全集，也不补写主测。下表按得出确定结论的次数分组。",
        "",
        line("版本",f"{TRIALS} 次全解","结果波动","全未决","累计成功","D 新增证明","历史丢失项"),
        line("---",*(["---:"]*6)),
    ]
    wins = {(m,h):sum(map(old.decision,rows)) for (m,h),rows in trials.items()}
    for m in METHODS:
        counts = [wins[m,h] for h in ids]
        lines.append(line(NAMES[m],counts.count(TRIALS),sum(0<n<TRIALS for n in counts),counts.count(0),
                          f"{sum(counts)}/{len(ids)*TRIALS}",
                          *(f"{sum(wins[m,h] for h in group)}/{len(group)*TRIALS}" for group in (gains,losses))))
    for title,group in (("D 曾新增的证明",gains),("D 曾丢失的结果",losses),("其余有差异的输入",ids-gains-losses)):
        if not group:
            continue
        lines += [
            "", "### "+title, "",
            line("输入","历史 C","C","D","E","E 阶段","E 主测 ms","C / D / E 复测成功次数","E 最大额外轮数"),
            line("---","---","---","---","---","---","---:","---:","---:"),
        ]
        for h in sorted(group,key=lambda h:info[h]["input"]):
            extra = [int(r[k]) for r in trials[E,h] for k in ("location_extra","context_extra") if r[k]]
            r = data[E][h]
            lines.append(line("`"+Path(info[h]["input"]).name+"`",*(data[m][h]["status"] for m in ALL),
                              prior.stage(r) or "—",round(float(r["elapsed_ms"])),
                              " / ".join(str(wins[m,h]) for m in METHODS),max(extra,default="—")))
    decisions = sum(measures[m]["solved"] for m in METHODS) + sum(wins.values())
    lines += [
        "",
        "额外轮数取复测返回的布尔上下文或位置掩码统计最大值，缺测记作 —。受进程硬超时影响，缺测不能视为未申请延长。",
        f"全部 {decisions} 份本轮确定结论均在冻结的 C/D 版本上独立重放，按原始 CHC 核验不变量或具体错误路径。",
        "",
        "[逐输入比较](comparison.csv) · [主测记录](runs.csv) · [复测记录](checks.csv) · [环境和指纹](settings.json)",
    ]
    return "\n".join(lines)+"\n"


def generated(inputs, extra):
    _, info, data, gains, losses, _ = inputs
    trials = validate(data,gains,losses,extra)
    return {"comparison.csv":old.csv_text(FIELDS,comparison(info,data,gains,losses,trials)),
            "RESULTS.md":render(inputs,trials)}


def manifest(root):
    return "".join(f"{base.sha(root/name)}  {name}\n" for name in FILES)


def archive(root, dest, workers):
    if dest.exists() and any(dest.iterdir()):
        raise FileExistsError("choose an empty archive directory")
    inputs = load(root)
    cfg,_,data,gains,losses,_ = inputs
    # A replay can be retried without changing the timed checks.
    cache = root/"checks.csv"
    stamp = root/"checks.sha256"
    raw = "".join(base.sha(root/name) for name in RAW)
    if cache.exists() and stamp.exists():
        if stamp.read_text() != raw+base.sha(cache):
            raise ValueError("checks or primary results changed")
    else:
        checks = diagnose(cfg,data,gains,losses)
        cache.write_text(old.csv_text(prior.EXTRA, checks), encoding="utf-8")
        stamp.write_text(raw+base.sha(cache))
    extra = list(old.read_table(cache,prior.EXTRA))
    files = generated(inputs,extra)
    replay(data,extra,workers)
    dest.mkdir(parents=True,exist_ok=True)
    for name in (*RAW,"checks.csv"):
        shutil.copyfile(root/name, dest/name)
    for name, content in files.items():
        (dest/name).write_text(content,encoding="utf-8")
    (dest/"SHA256SUMS").write_text(manifest(dest))


def audit(root, workers=0):
    inputs = load(root)
    extra = list(old.read_table(root/"checks.csv", prior.EXTRA))
    files = generated(inputs, extra)
    if (manifest(root) != (root/"SHA256SUMS").read_text()
            or any((root/name).read_text(encoding="utf-8") != v for name, v in files.items())):
        raise ValueError("archive mismatch")
    if workers:
        replay(inputs[2], extra, workers)
    print(f"Audited 805 inputs x 3 methods and {len(extra)} supplementary checks")


def repeat_tables(inputs, rows):
    cfg, info, data, gains, losses, _ = inputs
    rep = "repeat"
    versions = {**data, rep:rows}
    names = {**NAMES, rep:"E 完整复跑"}
    changed = {h for h in rows if rows[h]["status"] != data[E][h]["status"]}
    stable = solved(rows) & solved(data[E])
    header = ("sha256","input","target","prior_loss",ARCH,C,D,E,rep,"primary_ms","repeat_ms",
              "primary_stage","repeat_stage","proved_twice","violated_twice")
    paired = []
    for h in sorted(info):
        a, b = data[E][h], rows[h]
        paired.append(dict(sha256=h,input=info[h]["input"],target=int(h in gains),prior_loss=int(h in losses),
                           **{m:v[h]["status"] for m,v in versions.items()},
                           primary_ms=a["elapsed_ms"],repeat_ms=b["elapsed_ms"],
                           primary_stage=prior.stage(a),repeat_stage=prior.stage(b),
                           proved_twice=int(h in stable and b["status"]=="PROVED"),
                           violated_twice=int(h in stable and b["status"]=="VIOLATED")))
    out = [
        "# 保留后续预算的动态调度 · 独立完整复跑",
        "",
        f"复跑沿用主测 E 的求解器指纹、环境和 {cfg[E]['workers']} 个并发槽，每项 10 秒、1 GiB。"
        "单独按输入摘要升序提交 E 的全部 805 个任务，不与其他版本交错。两轮耗时受并发负载影响。",
        "第一轮仍作为与同批 C 和 D 对照的主测。按程序核对两轮判定，未择优合并。",
        "",
        line("版本","证明","检错","求解","超时","D 新增证明","D 曾丢失结果","累计秒"),
        line("---",*(["---:"]*7)),
    ]
    for m in (E,rep):
        v = versions[m]
        t = old.measure(list(v.values()))
        out.append(line(names[m],*(t["counts"][s] for s in old.DECISIONS),t["solved"],t["counts"]["TIMEOUT"],
                        f'{len(gains & solved(v,"PROVED"))}/4', f"{len(losses & solved(v))}/4",f'{t["elapsed"]:.2f}'))
    out += [
        "",
        line("相对基准","证明保留","新增","丢失","检错保留","新增","丢失"),
        line("---",*(["---:"]*6)),
    ]
    for m in (ARCH,C,D,E):
        out.append(line(names[m]+" → E 完整复跑",*(v for s in old.DECISIONS for v in delta(data[m],rows,s))))
    out += [
        "",
        f"两轮 E 在 {len(rows)-len(changed)}/805 项上判定一致，其中 {len(stable)} 项两轮均解出。"
        f"复跑的 {len(solved(rows))} 份确定结论都通过了独立重放。",
        "",
        "## 固定关注项及两轮判定变化项",
        "",
        line("程序","归档 C","同批 C","D","主测 E","复跑 E","主测 ms","复跑 ms"),
        line("---","---","---","---","---","---","---:","---:"),
    ]
    for h in sorted(affected(data,gains,losses)|changed,key=lambda h:info[h]["input"]):
        out.append(line("`"+Path(info[h]["input"]).name+"`",*(v[h]["status"] for v in versions.values()),
                        *(round(float(v[h]["elapsed_ms"])) for v in (data[E],rows))))
    out += ["","[主测和五轮复测](../RESULTS.md) · [逐程序核对](comparison.csv) · [复跑记录](runs.csv)"]
    return {"comparison.csv":old.csv_text(header,paired),"RESULTS.md":"\n".join(out)+"\n"}


def repeat(parent, source=None, workers=0):
    from .chc_reserve_repeat import settings
    dest = parent/"repeat"
    if source and dest.exists() and any(dest.iterdir()):
        raise FileExistsError("repeat is already archived")
    if manifest(parent) != (parent/"SHA256SUMS").read_text():
        raise ValueError("primary archive changed")
    inputs = load(parent)
    cfg,info,data,gains,losses,_ = inputs
    root = source or dest
    if json.loads((root/"settings.json").read_text()) != settings(cfg[E]):
        raise ValueError("repeat settings changed")
    records = list(old.read_table(root/"runs.csv",bench.FIELDS))
    rows = prior.check_rows(info,E,records)
    if list(rows) != sorted(info):
        raise ValueError("reordered repeat")
    trials = validate(data,gains,losses,list(old.read_table(parent/"checks.csv",prior.EXTRA)))
    _,_,external = old.load(old.ARCHIVE)
    refs = {r["sha256"]:r["label"] for r in old.read_table(old.ARCHIVE/"references.csv",old.REFERENCES)}
    for h,r in rows.items():
        votes = {**external[h],**{m:data[m][h] for m in ALL},"repeat":r}
        votes.update({(m,t):v for m in METHODS for t,v in enumerate(trials.get((m,h),[]))})
        if old.conflicts(votes,refs[h]):
            raise ValueError("contradictory repeat")
    files = repeat_tables(inputs,rows)
    if workers:
        replay({E:rows},[],workers)
    if source:
        dest.mkdir(parents=True,exist_ok=True)
        for name in RAW:
            shutil.copyfile(source/name,dest/name)
        for name,value in files.items():
            (dest/name).write_text(value,encoding="utf-8")
    checks = "".join(f"{base.sha(dest/name)}  {name}\n" for name in (*RAW,*files))
    if source:
        (dest/"SHA256SUMS").write_text(checks)
    if checks != (dest/"SHA256SUMS").read_text() or any(
            (dest/name).read_text(encoding="utf-8") != v for name,v in files.items()):
        raise ValueError("repeat archive mismatch")
    print("Verified independent 805-input reserved-or repeat")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", type=Path, default=run.ARCHIVE)
    parser.add_argument("--from-run", type=Path)
    parser.add_argument("--repeat",action="store_true")
    parser.add_argument("--replay", action="store_true")
    parser.add_argument("--workers", type=int, default=8)
    args = parser.parse_args()
    if args.workers < 1:
        parser.error("workers must be positive")
    if args.repeat:
        repeat(args.archive,args.from_run,args.workers if args.replay or args.from_run else 0)
    elif args.from_run:
        archive(args.from_run, args.archive, args.workers)
    if not args.repeat:
        audit(args.archive, args.workers if args.replay else 0)
