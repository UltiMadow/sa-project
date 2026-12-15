"""Recheck all available evidence, compare pairs, and report depth versus time limits."""

import argparse
import csv
import json
import math
from collections import Counter
from pathlib import Path
from statistics import median

from loopinv import golem, m41
from loopinv.challenge import verify_proof
from loopinv.suites import dump
from loopinv.trace import check_trace
from loopinv.verify import BASE, BMC, RECOVER
from . import deep, reachability as run
from .reachability import GOLEM, PROFILES, SPACER, UNBOUNDED_DEPTH as TIME

TITLES = {"deep": "Synthetic-Deep-Reachability", "aeval": "AE-VAL Multi-Phase / AE-VAL Unsafe"}
POSITIVE = {"PROVED", "VIOLATED"}


def validate(loop, row, expected, depth=None):
    status, method = row["status"], row["profile"]
    wall = float(row["elapsed_ms"])
    if not math.isfinite(wall) or wall < 0 or (status in POSITIVE and wall > run.TIMEOUT):
        raise ValueError("invalid measurement time")
    if status not in (expected, "ERROR", "UNKNOWN"):
        raise ValueError(f"conflict with reference: {row['case']} {method} {status}")
    trace, proof = row["trace"], row["invariant"]
    if bool(proof) != (status == "PROVED" and method != SPACER):
        raise ValueError("missing or unexpected proof")
    if bool(trace) != (status == "VIOLATED" and method not in (GOLEM, SPACER)):
        raise ValueError("missing or unexpected trace")
    if method in (BMC, TIME) and status != "ERROR":
        limit, n = int(row["last_unsat"]), int(row["queries"])
        if (status == "PROVED" or limit < -1 or n not in (limit+1, limit+2)
                or (method == BMC and (limit > 100 or n > 101))
                or (row["reason"] == "depth bound exhausted" and (limit != 100 or method != BMC))
                or (depth is not None and limit >= depth)):
            raise ValueError("invalid bounded search record")
    if proof:
        formula = golem.read_model(loop, proof) if method == GOLEM else proof
        verify_proof(loop, formula)
    if trace:
        data = json.loads(trace)
        check_trace(loop, data)
        if method in (BMC, TIME):
            if (data["source"] != "bmc" or limit+1 != data["depth"] or n != data["depth"]+1
                    or (depth is not None and depth != data["depth"])):
                raise ValueError("incorrect shortest depth")
        elif method != RECOVER or data["source"] not in ("ice-graph", "short-trace"):
            raise ValueError("incorrect trace origin")
        return data["depth"]
    return None


def audit(root, suite):
    folder = root / suite
    config = json.loads((folder / "config.json").read_text())
    if (config["suite"] != suite or config["profiles"] != json.loads(json.dumps(PROFILES))
            or config["timeout_ms"] != run.TIMEOUT or config["csv_sha256"] != m41.digest(folder / "results.csv")
            or config["inputs_sha256"] != m41.digest(run.directory(suite) / "dev.json")):
        raise ValueError("configuration or CSV hash mismatch")
    # Some Golem model definitions and concrete traces exceed the default CSV field size.
    csv.field_size_limit(64 * 1024**2)
    with (folder / "results.csv").open(encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    table = {(r["case"], r["profile"]): r for r in rows}
    cases, refs = run.load(suite), run.load(suite, "references.json")
    if len(table) != len(rows) or len(rows) != len(PROFILES) * len(cases):
        raise ValueError("missing or duplicate measurements")
    groups = []
    for case in cases:
        name = case["name"]
        loop = run.parse(case["spec"])
        ref = refs[name]
        depth = None
        if suite == "deep":
            deep.verify_reference(case["spec"], ref)
            depth = ref.get("depth")
            expected = "VIOLATED" if depth else "PROVED"
        else:
            expected = ref
        group = dict(name=name, expected=expected, family=case["family"], scale=case.get("scale"),
                     pair=case.get("pair", (case["family"], case.get("scale"))))
        for method in PROFILES:
            row = table.pop((name, method))
            if row["split"] != group["family"]:
                raise ValueError("wrong family")
            row["depth"] = validate(loop, row, expected, depth)
            group[method] = row
        if group[BMC]["depth"] is not None and group[TIME]["depth"] not in (None, group[BMC]["depth"]):
            raise ValueError("incompatible minimum depth")
        groups.append(group)
    if table or len({g["name"] for g in groups}) != len(cases):
        raise ValueError("inconsistent selection")
    return groups, config


def metrics(groups, method):
    rows = [g[method] for g in groups]
    counts = Counter(r["status"] for r in rows)
    times = sorted(float(r["elapsed_ms"]) for r in rows)
    completed = Counter(g["pair"] for g in groups if g[method]["status"] in POSITIVE)
    stops = Counter(r["reason"] for r in rows if r["status"] == "UNKNOWN")
    return dict(proved=counts["PROVED"], violated=counts["VIOLATED"], unknown=counts["UNKNOWN"],
                errors=counts["ERROR"], both=sum(n == 2 for n in completed.values()),
                timed_out=sum(n for reason, n in stops.items() if any(
                    k in reason.lower() for k in ("time budget", "timeout", "timed out", "canceled"))),
                seconds=round(sum(times)/1000, 3), median_ms=round(median(times), 3),
                p95_ms=times[math.ceil(.95*len(times))-1], stops=dict(stops),
                queries=sum(int(r["queries"] or 0) for r in rows) if method not in (SPACER, GOLEM) else None,
                max_trace=max((r["depth"] for r in rows if r["depth"] is not None), default=None))


def write_cases(out, groups):
    with (out / "decisions.csv").open("w", encoding="utf-8", newline="") as stream:
        writer = csv.writer(stream, lineterminator="\n")
        writer.writerow(["case", "family", "scale", "expected", *PROFILES, "recovered_depth",
                         "bmc_depth", "time_bmc_depth", "time_bmc_last_unsat"])
        for g in groups:
            writer.writerow([g["name"], g["family"], g["scale"], g["expected"],
                             *(g[m]["status"] for m in PROFILES), g[RECOVER]["depth"], g[BMC]["depth"],
                             g[TIME]["depth"], g[TIME]["last_unsat"]])


def report(root, out, suites=("aeval", "deep")):
    lines = ["# 多阶段循环和深层可达性评测", "",
             "每个输入、每种方法各有 10 秒。LoopInv 基线从提交 `154acbc` 加载，两个 ICE 版本都限 128 轮。"
             "Incremental BMC 检查 0 至 100 步，Time Budget 版本仅受时间限制。"
             "Z3 Spacer 使用 Fixedpoint。Golem 使用固定版本的 spacer 引擎和内部见证核验。",
             "", "每次调用使用独立进程，按输入轮换方法顺序。耗时包括失败运行、在线核验及外部工具启动，"
             "不含输入导入、Python 工作进程启动与离线重验。超时清理可能略超过预算，超预算的肯定答案不计入。"
             "每一对均含一个安全输入和一个错误输入，成对判定要求同一方法对两者都给出正确判定。"
             "异常行计入输入总数和累计时间，异常耗时含隔离进程启动。", ""]
    for suite in suites:
        groups, config = audit(root, suite)
        n = len(groups)//2
        if len({g["pair"] for g in groups}) != n or len({(g["pair"], g["expected"]) for g in groups}) != 2*n:
            raise ValueError("incomplete pairing")
        stats = {m: metrics(groups, m) for m in PROFILES}
        verified = sum(bool(g[m]["invariant"]) for g in groups for m in PROFILES)
        replayed = sum(bool(g[m]["trace"]) for g in groups for m in PROFILES)
        extra = [g["name"] for g in groups if g[TIME]["status"] == "VIOLATED" and g[BMC]["status"] != "VIOLATED"]
        lost = [g["name"] for g in groups if g[BMC]["status"] == "VIOLATED" and g[TIME]["status"] != "VIOLATED"]
        missed = [g["name"] for g in groups if g["expected"] == "VIOLATED" and g[TIME]["status"] != "VIOLATED"]
        gaps = [g["name"] for g in groups if all(g[m]["status"] not in POSITIVE for m in PROFILES)]
        open_safe = sum(g["name"] in gaps and g["expected"] == "PROVED" for g in groups)
        kept = sum(g[BASE]["status"] == g[RECOVER]["status"] == "PROVED" for g in groups)
        errors = [{k: g[m][k] for k in ("case", "profile", "reason")} for g in groups
                  for m in PROFILES if g[m]["status"] == "ERROR"]
        dump(out / suite / "audit.json", dict(inputs=len(groups), runs=len(groups)*len(PROFILES),
             csv_sha256=config["csv_sha256"], verified_proofs=verified, replayed_traces=replayed,
             time_bmc_added=extra, time_bmc_lost=lost, time_bmc_missed=missed, unsolved=gaps,
             unsolved_safe=open_safe, retained_proofs=kept, errors=errors, methods=stats))
        write_cases(out / suite, groups)
        lines += [f"## {TITLES[suite]}", "", f"共 {n} 对，{config['workers']} 个并行进程。"
                  f"离线验证 {verified} 份不变量，回放 {replayed} 条具体错误路径。", "",
                  "| 方法 | 安全证明 | 错误检出 | 成对判定 | 未定 | 其中超时 | 异常 | 判定率 | 累计秒 | 中位毫秒 | P95 毫秒 |",
                  "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|"]
        for method, s in stats.items():
            lines.append(f"| {method} | {s['proved']}/{n} | {s['violated']}/{n} | {s['both']}/{n} | "
                         f"{s['unknown']} | {s['timed_out']} | {s['errors']} | "
                         f"{(s['proved']+s['violated'])/len(groups):.2%} | {s['seconds']:.2f} | "
                         f"{s['median_ms']:.2f} | {s['p95_ms']:.2f} |")
        key = "scale" if suite == "deep" else "family"
        for error in errors:
            lines += ["", f"工具异常发生在 `{error['case']}` 的 {error['profile']}。"
                      f"进程返回 `{error['reason'].strip().rstrip(':')}`，保留原始记录。"]
        lines += ["", f"路径恢复保留了冻结版的 {kept}/{stats[BASE]['proved']} 份证明。"
                  f"取消 100 步上限后，BMC 新增 {len(extra)} 个检出，丢失 {len(lost)} 个，"
                  f"仍有 {len(missed)} 个错误未检出。六组方法共同未解的输入有 {open_safe} 个安全程序和"
                  f" {len(gaps)-open_safe} 个错误程序。", "",
                  "分组单元格为安全证明数 / 错误检出数。", "",
                  "| " + ("最短错误深度" if key == "scale" else "程序族") +
                  " | 对数 | " + " | ".join(PROFILES) + " |", "|---|---:|" + "---:|" * len(PROFILES)]
        for value in sorted({g[key] for g in groups}):
            subset = [g for g in groups if g[key] == value]
            numbers = [metrics(subset, m) for m in PROFILES]
            lines.append(f"| {value} | {len(subset)//2} | " +
                         " | ".join(f"{x['proved']} / {x['violated']}" for x in numbers) + " |")
        lines += ["", f"[逐例判定与深度]({suite}/decisions.csv) · [原始证据]({suite}/results.csv) · "
                  f"[核验及未解清单]({suite}/audit.json) · [配置]({suite}/config.json)", ""]
    lines += ["## 口径和限制", "",
              "AE-VAL 使用上游两组程序的预期标签。导入时逐项检查初始条件、完整转移和错误集合等价，"
              "并检查每对的入口与转移相同、错误集合互斥。转换等价本身不能证明标签。"
              "18 对留出程序只做输入核验。含 div 或 mod 的表达式保留精确 SMT 语义，"
              "这些表达式不作为线性模板，含非仿射更新时停用依赖仿射更新表的提示。",
              "", "合成集的安全参考不变量通过三项验证。错误路径用分段线性公式逐段证明每步可行，"
              "再以进度变量排除提前退出。参考答案在求解计时之外核验，未交给搜索器。",
              "", "离线重验 LoopInv 和 Golem 导出的不变量，以及路径恢复和 BMC 导出的错误证书。"
              "Golem 的错误判定依赖内部核验，Spacer 记录可达性答案。两者均对照参考标签，"
              "不计入本地具体路径回放数。时间取单轮实测，受机器负载影响。", ""]
    (out / "RESULTS.md").write_text("\n".join(lines), encoding="utf-8")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--results", type=Path, default=run.OUTPUT)
    parser.add_argument("--output-dir", type=Path)
    args = parser.parse_args()
    report(args.results, args.output_dir or args.results)
