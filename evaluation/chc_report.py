"""Audit the development matrix and render the CHC-COMP comparison."""

from __future__ import annotations

import argparse
import csv
import io
import json
import re
import sys
from collections import Counter, defaultdict
from concurrent.futures import ProcessPoolExecutor
from functools import partial
from multiprocessing import get_context
from pathlib import Path
from statistics import mean, median

from . import chc26, chc_baseline as bench, pinned
from .chc_baseline import FIELDS, LIMIT_MS, METHODS

ARCHIVE = bench.ROOT / "benchmarks/chc26/baseline"
DECISIONS = ("PROVED", "VIOLATED")
STATES = (*DECISIONS, "UNKNOWN", "TIMEOUT", "UNSUPPORTED", "ERROR")
NAMES = dict(zip(METHODS, ("LoopInv", "Spacer", "Golem", "ICE-DT"), strict=True))
LABELS = {"sat_validated": "PROVED", "sat": "PROVED", "unsat": "VIOLATED",
          "expected_true": "PROVED", "expected_false": "VIOLATED", "placeholder": None}
REFERENCES = ("sha256", "label")


def label(data):
    """Interpret the pinned YAML format only after solving, excluding placeholders."""
    if b"placeholder verdict" in data:
        return "placeholder"
    votes = re.findall(rb"(?m)^[ \t-]*majority_vote_verdict:[ \t]*(\w+)[ \t]*$", data)
    expected = re.findall(rb"(?m)^[ \t-]*expected_verdict:[ \t]*(true|false)\b", data)
    if len(expected) != 1 or len(votes) > 1:
        raise ValueError("ambiguous development metadata")
    value = expected[0].decode()
    tag = votes[0].decode() if votes else "expected_" + value
    if LABELS.get(tag) != ("PROVED" if value == "true" else "VIOLATED"):
        raise ValueError("unsupported or inconsistent verdict")
    return tag


def inventory():
    source = chc26.src
    chc26.verify_archive(source.ARCHIVE)
    rows = [r for r in chc26.read_rows(source.ARCHIVE) if r["split"] == "dev" and not r["duplicate_of"]]
    if len(rows) != 805 or len({r["sha256"] for r in rows}) != len(rows):
        raise ValueError("unexpected development split")
    return {r["sha256"]: r for r in rows}


def references(meta):
    # Load only task descriptions from the development partition.
    source = chc26.src
    get = source.reader(source.CACHE)
    files = get([r["task"] for r in meta.values()])
    labels = {}
    for (digest, r), data in zip(meta.items(), files, strict=True):
        if source.source(r["task"], data) != r["input"]:
            raise ValueError("metadata refers to a different input")
        labels[digest] = label(data)
    return labels


def csv_text(fields, rows):
    out = io.StringIO()
    writer = csv.DictWriter(out, fields, lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)
    return out.getvalue()


def read_table(path, fields):
    with path.open(encoding="utf-8", newline="") as f:
        reader = csv.DictReader(f)
        if tuple(reader.fieldnames or ()) != fields:
            raise ValueError(f"unexpected columns in {path}")
        for row in reader:
            if None in row or None in row.values():
                raise ValueError("malformed row")
            yield row


def check_matrix(meta, rows):
    table = {digest: {} for digest in meta}
    for r in rows:
        digest, method, status = r["sha256"], r["method"], r["status"]
        if digest not in table or method not in METHODS or method in table[digest]:
            raise ValueError("unexpected input, method, or duplicate row")
        if status not in STATES or not 0 < float(r["elapsed_ms"]) <= LIMIT_MS:
            raise ValueError("invalid status or time")
        if status == "TIMEOUT" and float(r["elapsed_ms"]) != LIMIT_MS:
            raise ValueError("timeout not charged at limit")
        if r["import_ms"] and not 0 <= float(r["import_ms"]) <= float(r["elapsed_ms"]):
            raise ValueError("invalid front-end timing")
        if method in ("spacer", "golem") and r["import_ms"]:
            raise ValueError("native solver with front-end timing")
        if method == "ice-dt" and status == "VIOLATED":
            raise ValueError("ICE-DT has no refutation procedure")
        if status in DECISIONS:
            if method in ("quadratic", "ice-dt"):
                allowed = ("rule-model",) if status == "PROVED" else ("trace", "segments")
                if not r["import_ms"] or not r["certificate"] or r["evidence"] not in allowed:
                    raise ValueError("missing certificate or import time")
            elif (r["evidence"] != ("native-answer" if method == "spacer" else "golem-validated")
                  or r["certificate"] or r["reason"] != ("sat" if status == "PROVED" else "unsat")):
                raise ValueError("invalid native answer")
        elif r["certificate"] or r["evidence"]:
            raise ValueError("evidence attached to a non-decision")
        table[digest][method] = r
    if any(set(group) != set(METHODS) for group in table.values()):
        raise ValueError("incomplete method matrix")
    return table


def validate_config(config):
    expected = dict(commit=bench.COMMIT, solver_sha256=bench.SOURCE,
                    runner_sha256=bench.sha(Path(bench.__file__)), upstream=chc26.src.REVISION,
                    dev_sha256=chc26.PARTITIONS["dev"], methods=list(METHODS),
                    timeout_ms=LIMIT_MS, address_space=bench.LIMIT_AS, ice_dt_rounds=bench.ROUNDS)
    if any(config.get(k) != v for k, v in expected.items()) or config["workers"] < 1:
        raise ValueError("runner, frozen version, split or settings changed")


def replay_one(item, *, package):
    digest, raw, rows = item
    sys.path.insert(0, str(package.parent))
    try:
        from loopinv import chc
        if Path(chc.__file__).parent != package:
            raise RuntimeError("non-frozen checker")
        program = chc.parse_chc(raw.decode("utf-8"))
        for row in rows:
            if row["status"] == "PROVED":
                program.check_invariant(row["certificate"])
            else:
                program.check_trace(json.loads(row["certificate"]))
        return len(rows)
    except Exception as exc:
        raise ValueError(f"certificate replay failed for {digest}") from exc
    finally:
        sys.path.pop(0)


def replay(table, workers):
    def tasks():
        for digest, raw in chc26.load_dev():
            selected = [table[digest][m] for m in ("quadratic", "ice-dt")
                        if table[digest][m]["status"] in DECISIONS]
            if selected:
                yield digest, raw, selected

    with pinned.package(commit=bench.COMMIT, source_sha256=bench.SOURCE) as package:
        with ProcessPoolExecutor(workers, mp_context=get_context("spawn")) as pool:
            return sum(pool.map(partial(replay_one, package=package), tasks()))


def measure(rows):
    counts = Counter(r["status"] for r in rows)
    solved = [float(r["elapsed_ms"]) for r in rows if r["status"] in DECISIONS]
    elapsed = [float(r["elapsed_ms"]) for r in rows]
    return dict(counts=counts, total=len(rows), solved=len(solved), elapsed=sum(elapsed)/1000,
                median=median(solved) if solved else None,
                mean=mean(elapsed), par2=(sum(solved) + (len(rows)-len(solved))*2*LIMIT_MS)/len(rows))


def decision(row):
    return row["status"] in DECISIONS


def conflicts(group, reference):
    answers = {r["status"] for r in group.values() if decision(r)}
    expected = LABELS[reference]
    return len(answers) > 1 or bool(expected and answers - {expected})


def rate(n, d):
    return f"{100*n/d:.2f}%" if d else "—"


def macro(meta, table, method, field):
    groups = defaultdict(list)
    for digest, info in meta.items():
        groups[info[field]].append(decision(table[digest][method]))
    return mean(mean(values) for values in groups.values())


def reason(row):
    if row["status"] == "TIMEOUT":
        return "达到进程时限"
    detail = row["reason"].lower()
    if row["status"] == "ERROR":
        if any(x in detail for x in ("out of memory", "memoryerror", "bad_alloc", "cannot allocate")):
            return "内存不足"
        if detail.startswith("exit -"):
            return "进程异常退出"
        return "其他异常"
    if row["status"] == "UNSUPPORTED":
        return "未支持"
    if "inconsistent ice sample" in detail:
        return "ICE 样本矛盾"
    if "depth bound" in detail:
        return "展开深度耗尽"
    if "round budget" in detail:
        return "候选轮数耗尽"
    if any(x in detail for x in ("timeout", "timed out", "time budget", "canceled")):
        return "求解器内部超时"
    return "其他未定"


def reference_text(refs):
    return csv_text(REFERENCES, (dict(sha256=h, label=t) for h, t in sorted(refs.items())))


def load(root):
    config = json.loads((root / "config.json").read_text())
    validate_config(config)
    meta = inventory()
    table = check_matrix(meta, read_table(root / "results.csv", FIELDS))
    return config, meta, table


def structure_tables(meta, table, refs):
    # The archived front-end audit is used for structure only. Its smoke-test
    # decisions never enter the timed solve or the comparison.
    path = bench.ROOT / "benchmarks/chc26/frontend/multi-dev.csv"
    with path.open(encoding="utf-8", newline="") as f:
        frontend = list(csv.DictReader(f))
    if len(frontend) != len(meta) or {r["sha256"] for r in frontend} != set(meta):
        raise ValueError("front-end and baseline inventories differ")
    groups = defaultdict(set)
    for r in frontend:
        key = "需要程序计数器" if int(r["pc"]) else "单关系混合状态" if int(r["bool_slots"]) else "单关系纯整数"
        groups[key].add(r["sha256"])
    lines = ["", "## 按输入结构比较", "",
             "| 前端结构 | 项数 | LoopInv | Spacer | Golem | ICE-DT |",
             "| --- | ---: | ---: | ---: | ---: | ---: |"]
    for name, ids in sorted(groups.items()):
        pairs = []
        for m in METHODS:
            c = Counter(table[h][m]["status"] for h in ids)
            pairs.append(f"{c['PROVED']} / {c['VIOLATED']}")
        lines.append(f"| {name} | {len(ids)} | " + " | ".join(pairs) + " |")
    lines.extend(["", "每格依次为安全证明数和错误检出数。分组仅使用导入记录中的程序计数器和布尔参数字段。",
                  "", "## 同一批输入上的标签一致率", "",
                  "| 参考方向 | 项数 | LoopInv | Spacer | Golem | ICE-DT |",
                  "| --- | ---: | ---: | ---: | ---: | ---: |"])
    for verdict, name in (("PROVED", "安全"), ("VIOLATED", "错误")):
        ids = [h for h in meta if LABELS[refs[h]] == verdict]
        rates = [rate(sum(table[h][m]["status"] == verdict for h in ids), len(ids)) for m in METHODS]
        lines.append(f"| {name} | {len(ids)} | " + " | ".join(rates) + " |")
    lines.extend(["", "分母按非占位的开发集参考方向划分，包含未定、超时和异常项。仅用于描述表现，标签可信度分层见上表。"])
    return lines


def report(config, meta, table, refs, *, include_structure=False):
    if set(meta) != set(refs) or not set(refs.values()) <= LABELS.keys():
        raise ValueError("incorrect development references")
    rows = {m: [g[m] for g in table.values()] for m in METHODS}
    totals = {m: measure(rows[m]) for m in METHODS}
    mismatch = [h for h in table if conflicts(table[h], refs[h])]
    outputs = {m: {h for h, group in table.items() if decision(group[m])} for m in METHODS}
    common = set.intersection(*outputs.values())
    models = sum(r["status"] == "PROVED" for m in ("quadratic", "ice-dt") for r in rows[m])
    traces = totals["quadratic"]["counts"]["VIOLATED"]
    lines = [
        "# CHC-COMP 2026 LIA-Lin 开发集基线",
        "",
        "[逐项结果和证书](results.csv) · [参考标签](references.csv) · [运行配置](config.json) · "
        "[复现说明](../../../README.md#chc-comp-开发集基线)",
        "",
        f"数据为固定开发集的 {len(meta)} 项，覆盖 {len({r['source'] for r in meta.values()})} 个来源、"
        f"{len({r['group'] for r in meta.values()})} 个程序族。"
        "不包含历史隔离或最终留出输入。每个方法每项只运行一次。",
        "",
        "## 判定与耗时",
        "",
        "| 方法 | 证明 | 检出错误 | 已判定 | 判定率 | 未定 | 超时 | 不支持 | 异常 |",
        "| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    for m in METHODS:
        t = totals[m]
        c = t["counts"]
        lines.append(f"| {NAMES[m]} | {c['PROVED']} | {c['VIOLATED']} | {t['solved']} | "
                     f"{rate(t['solved'], t['total'])} | {c['UNKNOWN']} | {c['TIMEOUT']} | "
                     f"{c['UNSUPPORTED']} | {c['ERROR']} |")
    lines.extend([
        "",
        "分母为全部开发输入。CHC 可满足对应安全证明，不可满足对应错误检出。"
        "超时指外部进程时限耗尽，求解器主动返回的未定单列。异常包括崩溃、内存不足或证书未通过。",
        "",
        "| 方法 | 总计时（秒） | 全集平均（秒） | 已判定中位数（秒） | 共同判定中位数（秒） | PAR-2（秒） | 来源平均判定率 | 程序族平均判定率 |",
        "| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
    ])
    for m in METHODS:
        t = totals[m]
        med = f"{t['median']/1000:.3f}" if t["median"] is not None else "—"
        paired = f"{median(float(table[h][m]['elapsed_ms']) for h in common)/1000:.3f}" if common else "—"
        lines.append(f"| {NAMES[m]} | {t['elapsed']:.2f} | {t['mean']/1000:.3f} | {med} | {paired} | "
                     f"{t['par2']/1000:.3f} | {macro(meta, table, m, 'source'):.2%} | "
                     f"{macro(meta, table, m, 'group'):.2%} |")
    lines.extend([
        "",
        f"四个方法共同判定 {len(common)} 项。平均耗时包含未定和异常，提前退出可能压低均值。"
        "总计时累加各进程的墙钟时间。PAR-2 将每个未判定项按 20 秒计，其余项使用实际时间，求全集平均。"
        "来源和程序族两列先在组内计算判定率，再对各组等权平均。",
        "",
        "### 随耗时增长的累计判定量",
        "",
        "| 方法 | 0.25 秒内 | 1 秒内 | 3 秒内 | 5 秒内 | 10 秒内 |",
        "| --- | ---: | ---: | ---: | ---: | ---: |",
    ])
    for m in METHODS:
        times = [float(r["elapsed_ms"]) for r in rows[m] if decision(r)]
        counts = [str(sum(t <= limit for t in times)) for limit in (250, 1000, 3000, 5000, LIMIT_MS)]
        lines.append(f"| {NAMES[m]} | " + " | ".join(counts) + " |")
    lines.extend([
        "",
        "各列从本次 10 秒预算的计时记录统计。若缩短求解器预算重新运行，内部调度也可能改变。",
        "",
        "## 参考标签和证书",
        "",
        "| 参考层级 | 项数 | LoopInv 一致 | Spacer 一致 | Golem 一致 | ICE-DT 一致 |",
        "| --- | ---: | ---: | ---: | ---: | ---: |",
    ])
    tags = [("sat_validated", "有验证记录的安全项"), ("sat", "投票安全项"),
            ("unsat", "投票错误项"), ("expected", "仅有预期值字段"), ("placeholder", "占位项")]
    for tag, name in tags:
        ids = [h for h, t in refs.items() if (t.startswith("expected_") if tag == "expected" else t == tag)]
        results = [str(sum(table[h][m]["status"] == LABELS[refs[h]] for h in ids)) for m in METHODS]
        if tag == "placeholder":
            results = ["—"] * len(METHODS)
        lines.append(f"| {name} | {len(ids)} | " + " | ".join(results) + " |")
    lines.extend([
        "",
        "参考信息仅在运行后从开发集描述文件提取。按 majority_vote_verdict 字段区分验证记录与投票。"
        "缺少该字段的非占位项单列。投票可能包含被比较工具的历史结果，不能等同于独立真值。"
        f"发现与参考方向或其他求解器方向冲突的输入共 {len(mismatch)} 项。",
        "",
        f"LoopInv 与 ICE-DT 共输出 {models} 份不变量，LoopInv 另输出 {traces} 份反例。"
        "两者在预算内复核原始规则上的不变量和具体轨迹。压缩轨迹在已验证的等价转移上回放。"
        "Golem 开启内部见证验证。Spacer 记录原生判定，未独立检查其证书。",
        "",
        "## 覆盖与能力差异",
        "",
        "| 对照方法 | 与 LoopInv 共同判定 | 仅 LoopInv 判定 | 仅对照方法判定 | 均未判定 |",
        "| --- | ---: | ---: | ---: | ---: |",
    ])
    ours = outputs["quadratic"]
    for m in METHODS[1:]:
        other = outputs[m]
        lines.append(f"| {NAMES[m]} | {len(ours & other)} | {len(ours-other)} | {len(other-ours)} | "
                     f"{len(meta)-len(ours | other)} |")
    lines.extend([
        "",
        f"四种方法并集判定 {len(set.union(*outputs.values()))} 项。"
        f"其中仅 LoopInv 判定 {len(ours - set.union(*(outputs[m] for m in METHODS[1:])))} 项。",
        "",
        "| 输入来源 | 程序数 | LoopInv 判定 | Spacer 判定 | Golem 判定 | ICE-DT 判定 |",
        "| --- | ---: | ---: | ---: | ---: | ---: |",
    ])
    for source, count in Counter(r["source"] for r in meta.values()).most_common():
        ids = {h for h, r in meta.items() if r["source"] == source}
        lines.append(f"| {source} | {count} | " + " | ".join(str(len(ids & outputs[m])) for m in METHODS) + " |")
    lines.extend([
        "",
        "## 未判定原因",
        "",
        "| 原因 | LoopInv | Spacer | Golem | ICE-DT |",
        "| --- | ---: | ---: | ---: | ---: |",
    ])
    reasons = {m: Counter(reason(r) for r in rows[m] if not decision(r)) for m in METHODS}
    for why in sorted(set().union(*reasons.values())):
        lines.append(f"| {why} | " + " | ".join(str(reasons[m][why]) for m in METHODS) + " |")
    lines.extend([
        "",
        "## 实验协议",
        "",
        f"- 使用提交 `{config['commit'][:12]}` 的冻结求解器，{config['workers']} 个并行工作线程，"
        f"系统可见 {config['cpus']} 个逻辑处理器。每项独立进程，墙钟上限 10 秒，虚拟地址空间上限 1 GiB。",
        "- 所有方法读取相同的匿名 SMT-LIB。计时覆盖启动、读取、导入、求解、方法自带的证书检查和退出。"
        "临时输入写盘、离线复核和结果汇总不计时。按摘要排序，分四轮轮换方法顺序。",
        f"- LoopInv 使用 quadratic 完整组合和默认深度策略。其 CHC 前端在 {sum(bool(r['import_ms']) for r in rows['quadratic'])} 项完成导入。"
        f"ICE-DT 使用项目复现的 ICE-DT-penalty，{config['ice_dt_rounds']} 轮上限，"
        f"同一前端在 {sum(bool(r['import_ms']) for r in rows['ice-dt'])} 项完成导入。"
        "ICE-DT 只生成安全证明，样本矛盾仍计未定。",
        f"- Spacer 使用 {config['z3']} 的 HORN 输入与 fp.engine=spacer。Golem {config['golem']} "
        "使用 QF_LIA、spacer 引擎及 --validate。两者直接处理原始 CHC。",
        "- 本表使用项目的硬件、时限和配置，结果只代表这次开发集实验。",
    ])
    if include_structure:
        lines.extend(structure_tables(meta, table, refs))
    if mismatch:
        lines.extend(["", "## 需复核的输入", ""])
        for h in mismatch:
            lines.append(f"- `{h}`，{refs[h]}，" + "，".join(
                f"{NAMES[m]} {table[h][m]['status']}" for m in METHODS))
    return "\n".join(lines) + "\n"


def manifest(root):
    files = ("config.json", "results.csv", "references.csv", "RESULTS.md")
    return "".join(f"{bench.sha(root / name)}  {name}\n" for name in files)


def archive(root, destination):
    config, meta, table = load(root)
    refs = references(meta)
    text = report(config, meta, table, refs, include_structure=True)
    if destination.exists() and any(destination.iterdir()):
        raise FileExistsError("choose an empty archive directory")
    destination.mkdir(exist_ok=True, parents=True)
    rows = []
    for digest in sorted(table):
        for method in METHODS:
            row = table[digest][method].copy()
            row["reason"] = row["reason"].replace(str(bench.ROOT), "<project>")
            rows.append(row)
    (destination / "config.json").write_bytes((root / "config.json").read_bytes())
    (destination / "results.csv").write_text(csv_text(FIELDS, rows), encoding="utf-8")
    (destination / "references.csv").write_text(reference_text(refs), encoding="utf-8")
    (destination / "RESULTS.md").write_text(text, encoding="utf-8")
    (destination / "SHA256SUMS").write_text(manifest(destination), encoding="utf-8")


def audit(root, workers=0):
    config, meta, table = load(root)
    labels = list(read_table(root / "references.csv", REFERENCES))
    refs = {row["sha256"]: row["label"] for row in labels}
    if (len(refs) != len(labels) or reference_text(refs) != (root / "references.csv").read_text()
            or manifest(root) != (root / "SHA256SUMS").read_text()
            or report(config, meta, table, refs, include_structure=True) != (root / "RESULTS.md").read_text()):
        raise ValueError("reference, report or archive mismatch")
    print(f"Audited {len(table)} development inputs x {len(METHODS)} methods")
    if workers:
        if refs != references(meta):
            raise ValueError("development labels differ from pinned YAML")
        checked = replay(table, workers)
        expected = sum(bool(r["certificate"]) for group in table.values() for r in group.values())
        if checked != expected:
            raise ValueError("certificate count mismatch")
        print(f"Replayed {checked} certificates on freshly imported inputs")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", type=Path, default=ARCHIVE)
    parser.add_argument("--from-run", type=Path, help="create a new archive from a complete run")
    parser.add_argument("--replay", type=int, default=0, metavar="WORKERS",
                        help="also check cached labels and certificates from frozen code")
    args = parser.parse_args()
    if args.replay < 0:
        parser.error("negative replay worker count")
    if args.from_run:
        archive(args.from_run, args.archive)
    audit(args.archive, args.replay)


if __name__ == "__main__":
    main()
