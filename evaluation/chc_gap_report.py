"""Archive and audit the development-only ICE-DT proof gap and its diagnostic probes."""

from __future__ import annotations

import argparse
import json
from collections import Counter
from pathlib import Path
from statistics import median

from . import chc_baseline as base, chc_gap as gap, chc_gap_check as check, chc_report as baseline

META = ("source", "group", "input", "dt_ms", "spacer", "golem")
FIELDS = (*check.FIELDS, *META, *gap.MODES)
POOLS = ("unary_conj", "fixed", "static", "octagon", "with_dt_tests")
STATES = ("PROVED", "UNKNOWN", "TIMEOUT", "ERROR")


def matrix(ids, rows):
    result = {h: {} for h in ids}
    for r in rows:
        h, mode, status = r["sha256"], r["mode"], r["status"]
        if h not in result or mode not in gap.MODES or mode in result[h]:
            raise ValueError("unexpected input or duplicate probe")
        elapsed = float(r["elapsed_ms"])
        if status not in STATES or not 0 < elapsed <= base.LIMIT_MS:
            raise ValueError("invalid timing or status")
        if status == "TIMEOUT" and elapsed != base.LIMIT_MS:
            raise ValueError("unbilled timeout")
        proved = status == "PROVED"
        if (bool(r["certificate"]) != proved or (r["verified"] == "1") != proved
                or (r["certificate"] == "@native-Q") != (proved and mode == "post")):
            raise ValueError("inconsistent certificate")
        if proved and (not r["import_ms"] or not r["ice_ms"]):
            raise ValueError("missing proof timing")
        if r["cap_ms"] and not 0 < int(r["cap_ms"]) <= (8000 if mode == "extended" else 2000):
            raise ValueError("invalid proof budget")
        if mode != "original" and r["fallback_ms"]:
            raise ValueError("unexpected fallback")
        result[h][mode] = r
    if any(set(rows) != set(gap.MODES) for rows in result.values()):
        raise ValueError("incomplete probes")
    return result


def load_run(root):
    baseline.audit(baseline.ARCHIVE)
    settings, meta, table = baseline.load(baseline.ARCHIVE)
    ids = gap.select_gap(table)
    if len(ids) != 109 or any(table[h]["quadratic"]["status"] != "TIMEOUT" for h in ids):
        raise ValueError("unexpected ICE-DT gap")
    config = json.loads((root / "config.json").read_text())
    expected = dict(commit=base.COMMIT, solver_sha256=base.SOURCE, memory=base.LIMIT_AS,
                    timeout_ms=base.LIMIT_MS, modes=list(gap.MODES),
                    baseline_sha256=base.sha(baseline.ARCHIVE / "results.csv"),
                    runner_sha256=base.sha(Path(gap.__file__)))
    if any(config.get(k) != v for k, v in expected.items()) or not 1 <= config["workers"] <= settings["cpus"]:
        raise ValueError("baseline, solver, runner or settings changed")
    return config, meta, table, matrix(ids, baseline.read_table(root / "probes.csv", gap.FIELDS))


def details(h, meta, table, rows):
    return dict(source=meta[h]["source"], group=meta[h]["group"], input=meta[h]["input"],
                dt_ms=table[h]["ice-dt"]["elapsed_ms"], spacer=table[h]["spacer"]["status"],
                golem=table[h]["golem"]["status"], **{m: r["status"] for m, r in rows[h].items()})


def validate(cases, meta, table, rows):
    if [c["sha256"] for c in cases] != sorted(rows):
        raise ValueError("missing, unexpected or unsorted cases")
    for c in cases:
        h = c["sha256"]
        if any(c[k] != v for k, v in details(h, meta, table, rows).items()):
            raise ValueError("case metadata or outcomes differ")
        d, n = int(c["width"]), int(c["constant_count"])
        for key, size in (("fixed_size", 1+d*(d+1)*n), ("unary_size", 1+2*d*n)):
            if int(c[key]) != size:
                raise ValueError("incorrect pool size")
        for mode, r in rows[h].items():
            size = c["unary_size" if mode == "unary" else "fixed_size"]
            if r["ready"] == "1" and r["fixed_count"] != size:
                raise ValueError("unexpected fixed pool")
        if c["kind"] not in ("bool", "pair", "tree") or c["post_exact"] != "1":
            raise ValueError("unexpected certificate or postcondition")
        if c["property_enabled"] != c["entry_exact"] or bool(c["entry_blockers"]) != (c["entry_exact"] == "0"):
            raise ValueError("inconsistent syntax flags")
        if c["kind"] != "tree" and (not c["normalized"] or c["fixed"] != "YES" or c["comparisons"] != "1"):
            raise ValueError("missing single-split proof")
        solved = False
        for pool in POOLS:
            if c[pool] not in ("YES", "NO", "UNKNOWN") or (solved and c[pool] != "YES"):
                raise ValueError("inconsistent conjunction results")
            solved = c[pool] == "YES"


def replay(table, rows, workers):
    from . import chc26
    inputs = {h: raw for h, raw in chc26.load_dev() if h in rows}
    if set(inputs) != set(rows):
        raise ValueError("missing development program")
    results = {h: list(group.values()) for h, group in rows.items()}
    return check.analyze(inputs, table, results, workers)


def med(rows, key):
    numbers = [float(r[key]) for r in rows if r[key]]
    return f"{median(numbers):,.2f}" if numbers else "—"


def md(*cells):
    return "| " + " | ".join(map(str, cells)) + " |"


def render(config, cases, rows):
    modes = {m: [g[m] for g in rows.values()] for m in gap.MODES}
    original = modes["original"]
    hit = {m: {r["sha256"] for r in rs if r["status"] == "PROVED"} for m, rs in modes.items()}
    post, unary = hit["post"], hit["unary"]
    fixed = {c["sha256"] for c in cases if c["fixed"] == "YES"}
    unary_conj = {c["sha256"] for c in cases if c["unary_conj"] == "YES"}
    trees = [c for c in cases if c["kind"] == "tree"]
    blockers = Counter(c["entry_blockers"] for c in cases)
    sources = Counter(c["source"] for c in cases)
    groups = Counter(c["group"] for c in cases)
    gated = {c["sha256"] for c in cases if c["property_enabled"] == "0"}
    n = len(cases)
    lines = [
        "# CHC-COMP 2026 LIA-Lin 开发集的 ICE-DT 证明差集", "",
        "[原始对照](../baseline/RESULTS.md) · [逐项诊断](cases.csv) · [计时和证书](probes.csv) · "
        "[配置](config.json) · [复现](../../../README.md#ice-dt-证明差集诊断)", "",
        f"固定原始对照中的 {n} 项。项目复现的 ICE-DT-penalty 给出证明，LoopInv 全部在 10 秒超时。"
        f"ICE-DT 端到端耗时中位数为 {med(cases, 'dt_ms')} ms。"
        f"其中 Spacer 证明 {sum(c['spacer']=='PROVED' for c in cases)} 项，"
        f"Golem 证明 {sum(c['golem']=='PROVED' for c in cases)} 项。", "",
        f"**主要发现**　仅固定池的一元边界就能合取证明 {len(unary_conj)}/{n} 项，完整固定池能证明 {len(fixed)} 项。"
        f"直接把安全性质 Q 作为不变量可证明 {len(post)} 项，其中 {len(post & gated)} 项被入口语法条件挡住。"
        f"仅从初始固定池撤下两变量差值可证明 {len(unary)} 项。两种做法重叠 {len(unary & post)} 项。", "",
        "## 证书与限时对照", "",
        "| ICE-DT 证书 | 项数 | 固定合取有解 | 原策略复跑 | 证明预算增至 8 秒 | 固定池仅一元 | 直接验证 Q |",
        "| --- | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    for kind, label in (("bool", "单个布尔位"), ("pair", "两布尔位之差"), ("tree", "多比较树"), ("", "合计")):
        ids = {c["sha256"] for c in cases if not kind or c["kind"] == kind}
        lines.append(md(label, len(ids), len(ids & fixed),
                        *(len(ids & hit[m]) for m in ("original", "extended", "unary", "post"))))
    lines.extend([
        "", "布尔位用整数 0/1 编码。将树中的 `not (x ≤ 0)` 化成 `−x ≤ −1`，"
        "在实际生成的固定池中逐个查找，按原始 Horn 规则重验命中的单比较证书。多比较树另做合取消去实验。", "",
        "| 诊断 | 证明 | 比例 | 未定 | 超时 | 异常 | 证明阶段中位 ms | 有阶段计时 | 进程中位 ms |",
        "| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
    ])
    for mode, label in (("original", "原策略复跑"), ("extended", "扩大证明预算"),
                        ("unary", "缩小固定池"), ("post", "直接验证 Q")):
        rs = modes[mode]
        counts = Counter(r["status"] for r in rs)
        lines.append(md(label, counts["PROVED"], f"{counts['PROVED']/n:.1%}", *(counts[s] for s in STATES[1:]),
                        med(rs, "ice_ms"), sum(bool(r["ice_ms"]) for r in rs), med(rs, "elapsed_ms")))
    fallback = sum(float(r["fallback_ms"] or 0) for r in original)
    total = sum(float(r["elapsed_ms"]) for r in original)
    timed = [r for r in original if r["setup_ms"]]
    largest = Counter(max(gap.TIMERS, key=lambda k: float(r[k+"_ms"])) for r in timed)
    lines.extend([
        "", f"每次用冻结版 `{config['commit'][:7]}`、独立进程、10 秒墙钟上限、1 GiB、"
        f"{config['workers']} 个并发任务，按模式分批各测一次。计时进程只读取匿名程序，不读取任何证书或标签。"
        "每个成功项都通过原始 CHC 规则核验。计时插桩和系统负载会引入波动，原始对照保留原判。", "",
        "- 原策略运行完整组合。导入后的初始证明预算为剩余时间的四分之一，最多 2 秒。"
        "穿插证伪可暂停证明计时，两次探测未命中还可触发续时。"
        "扩大预算仅将此上限策略换为最多 8 秒。缩小固定池保留原有预算、语法、守卫和自适应生成，仍可产生关系谓词。",
        "- 扩大预算和缩小固定池两组都在切换到末尾证伪搜索时结束。直接验证 Q 不建池，限 2 秒。"
        "证明阶段含成功和失败尝试，Q 列仅计构造与验证条件检查。进程计时另含启动、导入和成功证书核验。"
        "空缺阶段计时剔除，外层超时按 10 秒计。不同停止条件的进程时间不可直接换算成加速比。",
        f"- 只有 Q 命中 {len(post-unary)} 项，只有缩小固定池命中 {len(unary-post)} 项"
        f"（仅比较这两组），并集为 {len(unary | post)}。与固定合取可解集相比，"
        f"并集遗漏 {len(fixed-(unary | post))} 项，额外覆盖 {len((unary | post)-fixed)} 项。"
        "并集仅反映互补性，组合调度仍需独立评测。", "",
        "## 入口语法如何影响 Q", "",
        "对这批 CHC，Q 为错误条件的否定。检验 Q 需要确认所有初始状态满足 Q，"
        "所有从 Q 出发的转移仍满足 Q，并且 Q 排除错误。入口始终使用真实公式。"
        "关系式前端分别尝试把入口 P 与 Q 转成候选语法，随后将两个成功标记相与。"
        "只要入口转换失败，`synthesis.synthesize` 就会跳过整个 `PropertyGuide`，连单独的 Q 也被跳过。", "",
        f"所有 {n} 项的 Q 都能精确打印。{blockers['bool-eq']} 项的入口含布尔等式，"
        f"{blockers['div+mod']} 项含整数除法和取模，{blockers['']} 项的入口也能打印。"
        f"直接验证时 {len(post)} 项成功，分别回放了原生公式和打印文本，"
        f"{sum(r['reason']=='preservation' for r in modes['post'])} 项在归纳保持条件上失败。"
        "保持失败只说明 Q 过弱，失败边的起点可能不可达。", "",
        "## 时间花在哪里", "",
        "固定池为一个假谓词、每个变量的正负方向及所有有序变量差。设状态宽度为 d，常数个数为 k，"
        "则原池有 `1 + k·d·(d+1)` 项，缩减后有 `1 + 2·k·d` 项。"
        "其他来源的候选另计。每个候选都要创建选择变量，并编码最小化所选个数的目标。", "",
        "| 指标（中位数） | 原策略 | 缩小固定池 |", "| --- | ---: | ---: |",
    ])
    for label, key in (("固定谓词数", "fixed_size"), ("送入 ICE 的候选总数", "pool"),
                       ("构造固定谓词 ms", "fixed_ms"), ("初始化搜索器 ms", "setup_ms"),
                       ("其中构造优化目标 ms", "objective_ms"), ("选择 ms", "select_ms"),
                       ("反例精化 ms", "refine_ms"), ("构造和检查验证条件 ms", "vc_ms"),
                       ("搜索轮数", "rounds"), ("ICE 历史样本数", "samples")):
        if key == "fixed_size":
            lines.append(md(label, med(cases, key), med(cases, "unary_size")))
        else:
            lines.append(md(label, med(original, key), med(modes["unary"], key)))
    lines.extend([
        "", f"原策略有 {len(timed)} 条阶段记录。初始化未完成 {sum(r['ready']=='0' for r in timed)} 项，"
        f"没有发起选择查询 {sum(r['selections']=='0' for r in timed)} 项，"
        f"没有记录 ICE 反例 {sum(r['samples']=='0' for r in timed)} 项，"
        f"进入线性拟合阶段 {sum(r['linear_started']=='1' for r in timed)} 项。"
        "这些情况有重叠，表中的零包含未进入该阶段。优化目标时间已包含在初始化内，各中位数不能相加。", "",
        "逐项比较固定谓词构造、初始化、选择、精化、验证和穿插证伪六项累计时间。"
        f"耗时最长的环节中，初始化占 {largest['setup']} 项，选择占 {largest['select']} 项，"
        f"精化占 {largest['refine']} 项。"
        f"另有 {sum(bool(r['fallback_ms']) for r in original)} 项进入末尾证伪，"
        f"该阶段中位 {med(original, 'fallback_ms')} ms，合计占原策略进程总时间的 {fallback/total:.1%}。"
        "这里的输入都已证安全，末尾 BMC 无法补出安全证明。这一占比不能用于推断错误程序上的调度收益。", "",
        "| 状态宽度 | 项数 | 固定池中位数 | 未完成初始化 | 无选择查询 | 缩小池后证明 | Q 证明 |",
        "| --- | ---: | ---: | ---: | ---: | ---: | ---: |",
    ])
    for lo, hi in ((1, 32), (33, 64), (65, 96), (97, None)):
        group = [c for c in cases if lo <= int(c["width"]) and (hi is None or int(c["width"]) <= hi)]
        ids = {c["sha256"] for c in group}
        rs = [rows[h]["original"] for h in ids]
        lines.append(md(f"{lo}–{hi}" if hi else f"≥{lo}", len(ids), med(group, "fixed_size"),
                        sum(r["ready"] == "0" for r in rs), sum(r["selections"] == "0" for r in rs),
                        len(ids & unary), len(ids & post)))
    lines.extend([
        "", "例如 `e525321d` 有 113 个状态变量和 7 个常数，固定池共 90,175 项。"
        "ICE-DT 证书等价于 `−x73 ≤ −1`，直接检查 Q 就能验证安全。", "",
        "## 哪些程序确实需要更多表达能力", "",
        "对余下的多比较证书，离线使用 Houdini 检查有限谓词合取。先取全部候选，每次用入口反例"
        "或归纳反例的后继删去在该点为假的谓词。任何可行子合取都必须接受这个点，因而不会被误删。"
        "最强归纳合取仍包含错误状态时，任何更弱子合取也会失败。每池最多 30 秒，超时记 UNKNOWN。", "",
        "先比较一元池和完整固定池，后者无解也排除前者。静态池补入更新、守卫、分支与语法原子，随后加入已有常数下的"
        " `±(xi+xj) ≤ c`。最后列额外给出 ICE-DT 树各分裂条件及其整数补集，只允许合取。"
        "最后一列使用已知答案，仅用于离线分析。成功证书经原始规则核验，超集直接继承已知成功。", "",
        "| 摘要前缀 | 宽度 | 不同分裂 | 一元 | 固定 | 静态 | 加和方向 | 加树中双向原子 |",
        "| --- | ---: | ---: | --- | --- | --- | --- | --- |",
    ])
    for c in trees:
        lines.append(md(c["sha256"][:8], c["width"], c["distinct_tests"], *(c[p] for p in POOLS)))
    lines.extend([
        md("有解项数", "—", "—", *(sum(c[p] == "YES" for c in trees) for p in POOLS)), "",
        "- `c294bfd4` 的单比较证书 `x12 − x64 ≤ −1` 在 56,071 个固定谓词中。"
        "两个变量都是布尔位，在有效状态上等价于 `x12 ≤ 0 ∧ −x64 ≤ −1`。"
        "两条一元边界均已在池中，合取证书通过原始规则回放。限时搜索仍漏掉了它。"
        "`f1f62ef1` 则在固定池外，缩小固定池后仍可由后续生成补出含和方向的证明。",
        "- `6704775e` 存在严格的非凸见证。在 `(pc,x0,x1,x2,x3)` 编码中，"
        "规则 4 可达 `(2,3,2,0,0)`，规则 2 再到 A = `(0,3,2,0,0)`。"
        "规则 4 也能直接到 B = `(2,−1,−2,0,0)`。整数中点 `(1,1,0,0,0)` 满足错误规则 6。"
        "每条边都以原始规则独立核验。任何包含 A 和 B 的单个全局线性等式与不等式合取也包含中点。"
        "这里没有声称中点可达。分控制点不变量可避开这个几何限制。",
        "- 其余 NO 仅排除相应的有限合取空间。未排除新线性方向、同余、分控制点求解等方案。", "",
        "## 直接检查 Q 和缩小固定池均未解决的程序", "",
        "| 输入 | 摘要前缀 | 固定合取 | 加和方向 | ICE-DT ms | Spacer | Golem |",
        "| --- | --- | --- | --- | ---: | --- | --- |",
    ])
    for c in cases:
        if c["sha256"] not in post | unary:
            lines.append(md(f"`{Path(c['input']).name}`", c["sha256"][:8], c["fixed"], c["octagon"],
                            c["dt_ms"], c["spacer"], c["golem"]))
    lines.extend([
        "", "## 数据范围与下一步", "",
        f"差集来自 {len(groups)} 个划分组，最大组 {max(groups.values())} 项。"
        + "、".join(f"{k} 有 {v} 项" for k, v in sources.most_common()) + "。"
        "该差集按双方求解结果事后选取，不宜外推至全部 805 项或最终留出集。", "",
        "首先独立判断 Q 的可打印性，只有 P 和 Q 都精确时才尝试候选式 `P ∨ Q`。"
        "然后在小池失败时按需增加差值与和方向。分别在全开发集观察新增证明、丢失证明、错误检出和端到端时间。"
        "最后针对多控制点和非凸程序比较分位置学习与析取。", "",
        "`cases.csv` 按 SHA-256 连接原始记录，含来源、划分组、入口阻塞原因和各池结论。"
        "`fixed_rounds=0` 表示直接核验单比较证书。"
        "`probes.csv` 的 `@native-Q` 指从原始错误条件重建的公式。空白字段表示不适用或进程终止前未输出。",
    ])
    return "\n".join(lines) + "\n"


def manifest(root):
    files = ("config.json", "probes.csv", "cases.csv", "RESULTS.md")
    return "".join(f"{base.sha(root / name)}  {name}\n" for name in files)


def archive(root, dest, workers):
    config, meta, table, rows = load_run(root)
    if dest.exists() and any(dest.iterdir()):
        raise FileExistsError("choose an empty archive directory")
    cases = replay(table, rows, workers)
    for c in cases:
        c.update(details(c["sha256"], meta, table, rows))
    dest.mkdir(exist_ok=True, parents=True)
    for name in ("config.json", "probes.csv"):
        (dest / name).write_bytes((root / name).read_bytes())
    (dest / "cases.csv").write_text(baseline.csv_text(FIELDS, cases), encoding="utf-8")
    cases = list(baseline.read_table(dest / "cases.csv", FIELDS))
    validate(cases, meta, table, rows)
    (dest / "RESULTS.md").write_text(render(config, cases, rows), encoding="utf-8")
    (dest / "SHA256SUMS").write_text(manifest(dest), encoding="utf-8")


def audit(root, workers=0):
    config, meta, table, rows = load_run(root)
    cases = list(baseline.read_table(root / "cases.csv", FIELDS))
    validate(cases, meta, table, rows)
    if (manifest(root) != (root / "SHA256SUMS").read_text()
            or render(config, cases, rows) != (root / "RESULTS.md").read_text(encoding="utf-8")):
        raise ValueError("archive mismatch")
    if workers:
        for c, other in zip(cases, replay(table, rows, workers), strict=True):
            # Z3 may return different eliminating points in different worker processes.
            if any(c[k] != str(other[k]) for k in check.FIELDS if k != "fixed_rounds"):
                raise ValueError(f"proof or conjunction result changed for {c['sha256']}")
        print("Replayed original and diagnostic proofs, conjunction checks and midpoint witness")
    print(f"Audited {len(rows)} development cases x {len(gap.MODES)} probes")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", type=Path, default=gap.ARCHIVE)
    parser.add_argument("--from-run", type=Path)
    parser.add_argument("--workers", type=int, default=4)
    parser.add_argument("--replay", action="store_true")
    args = parser.parse_args()
    if args.workers < 1:
        parser.error("worker count must be positive")
    if args.from_run:
        archive(args.from_run, args.archive, args.workers)
    audit(args.archive, args.workers if args.replay else 0)


if __name__ == "__main__":
    main()
