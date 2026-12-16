"""Build, audit or replay the paired native-baseline gap analysis."""

from __future__ import annotations

import argparse
import csv
import json
import shutil
from collections import Counter
from pathlib import Path
from statistics import median

from . import chc_baseline as base, chc_native_check as check, chc_native_gap as run
from . import chc_native_language as lang, chc_native_models as models, chc_report as old

MODES = (*run.MODES, "induction")
RAW = tuple(m + ".jsonl" for m in (*MODES, "models"))
FRONT = run.ROOT / "benchmarks/chc26/frontend/multi-dev.csv"
SHAPES = {"mixed": "单关系，含布尔", "multi": "多关系", "integer": "单关系，纯整数", "all": "合计"}
OK = {"PROVED", "INDUCTIVE", "YES"}
FAILED = {"step", "bad", "init"}


def shape(row):
    if row["pc"] == "1":
        return "multi"
    return "mixed" if int(row["bool_slots"]) else "integer"


def read_probes(root, gap, front):
    probes, configs = {}, []
    for m in MODES:
        cfg, *rows = map(json.loads, (root/(m+".jsonl")).read_text().splitlines())
        if (cfg != run.config(m, cfg["workers"]) or [r["sha256"] for r in rows] != sorted(gap)
                or cfg["workers"] < 1):
            raise ValueError(f"unknown configuration or missing cases for {m}")
        configs.append(cfg["workers"])
        probes[m] = {r["sha256"]: r for r in rows}
        for h, row in probes[m].items():
            if (row["mode"] != m or not 0 < row["elapsed_ms"] <= cfg["timeout_ms"]
                    or (row["status"] in ("PROVED", "YES")) != bool(row.get("certificate"))):
                raise ValueError(f"invalid probe for {h}")
            allowed = {"TIMEOUT", "OOM", "UNKNOWN"}
            if m in run.PROFILES:
                allowed.add("PROVED")
                attempts = row["attempts"]
                if len(attempts) > 2 or (m == run.PROFILES[0] and not attempts):
                    raise ValueError("missing or extra ICE attempts")
                if attempts and attempts[0]["cap_ms"] > (2000 if m == run.PROFILES[0] else 8000):
                    raise ValueError("unexpected ICE cap")
            elif m == "induction":
                allowed.update(("INDUCTIVE", "OPEN"))
                if row["status"] == "INDUCTIVE" and not 1 <= row["depth"] <= lang.MAX_DEPTH:
                    raise ValueError("invalid depth")
            else:
                allowed.update(("NO", "YES"))
                expected = lang.language(front[h]["pc"] == "1", int(front[h]["bool_slots"]), m)
                if row.get("language", expected) != expected or (row["status"] == "NO" and "bad_rule" not in row):
                    raise ValueError("invalid language or missing rule")
            if row["status"] not in allowed:
                raise ValueError(f"failed diagnostic {m}, {h}")
    if len(set(configs)) != 1:
        raise ValueError("worker count changed")
    return probes, configs[0]


def load(root):
    gap, meta, main, table = run.cohort()
    with FRONT.open(encoding="utf-8") as f:
        front = {row["sha256"]: row for row in csv.DictReader(f)}
    if front.keys() != main.keys() or any(r["status"] != "IMPORTED" for r in front.values()):
        raise ValueError("unexpected development front end coverage")
    refs = {r["sha256"]: r["label"] for r in old.read_table(old.ARCHIVE/"references.csv", old.REFERENCES)}
    probes, workers = read_probes(root, gap, front)
    return gap, meta, main, table, front, refs, probes, workers


def valid(row):
    return row.get("status") == "CHECKED" and row.get("original") == "pass"


def paired(inputs, native, hints):
    gap, meta, main, table, front, refs, probes, _ = inputs
    for h in sorted(gap):
        info = meta[h]
        r = dict(sha256=h, input=info["input"], family=info["family"], group=info["group"],
                 owner=gap[h], shape=shape(front[h]), reference=refs[h],
                 relation_count=front[h]["relations"],
                 **{k: front[h][k] for k in ("int_slots", "bool_slots", "init", "step", "bad")},
                 main=main[h]["status"], main_ms=main[h]["elapsed_ms"], ice_dt=table[h]["ice-dt"]["status"])
        r.update(sorted(hints[h].items()))
        for m in models.EXTERNAL:
            n = native[h].get(m, {})
            r[m] = table[h][m]["status"]
            r[m+"_ms"] = table[h][m]["elapsed_ms"]
            for key in ("status", "original", "clauses", "nontrivial", *check.FEATURES,
                        *("drop_"+k for k in check.FEATURES)):
                r[m+"_"+key] = n.get(key, "")
        for m in MODES:
            row = probes[m][h]
            r[m], r[m+"_ms"] = row["status"], row["elapsed_ms"]
            if m in run.PROFILES:
                r[m+"_attempts"] = len(row["attempts"])
                r[m+"_fallback_ms"] = row.get("fallback_ms", "")
                first = next(iter(row["attempts"]), {})
                for key in ("pool", "ready", "layered", "setup_ms", "select_ms", "refine_ms", "vc_ms",
                            "early_ms", "probe_ms", "rounds", "samples", "linear", "reason"):
                    r[m+"_first_"+key] = first.get(key, "")
            elif m == "induction":
                r["depth"] = row.get("depth", "")
            else:
                r[m+"_language"] = row.get("language", "")
                r[m+"_bad_rule"] = row.get("bad_rule", "")
        yield r


def line(*items):
    return "| " + " | ".join(map(str, items)) + " |"


def report(inputs, native, hints):
    gap, meta, main, table, front, refs, probes, workers = inputs
    p, extended, bounds, richer, ind = (probes[m] for m in MODES)
    all_ids = set(gap)
    ours = {h for h in main if main[h]["status"] == "PROVED"}
    s, g = [{h for h in main if table[h][m]["status"] == "PROVED"} for m in models.EXTERNAL]
    assert all_ids == (s | g) - ours
    groups = {k: {h for h in all_ids if k == "all" or shape(front[h]) == k} for k in SHAPES}
    mixed = groups["mixed"]
    solved = [{h for h, row in a.items() if row["status"] in OK} for a in probes.values()]
    rerun, long, unary, plus, depths = solved
    ext = {m: {h for h in gap if valid(native[h].get(m, {}))} for m in models.EXTERNAL}
    rejected = [(h, m, n) for h, rows in native.items() for m, n in rows.items() if not valid(n)]
    errors = {h for h in gap if main[h]["status"] == "ERROR"}
    if any("out of memory" not in main[h]["reason"] for h in errors):
        raise ValueError("unexpected archived error")
    def families(ids):
        return len({meta[h]["group"] for h in ids})

    def med(seq):
        values = list(seq)
        return f"{median(values):.1f}" if values else "—"

    def dropped(m, key):
        return {h for h in ext[m] if native[h][m].get("drop_"+key) in FAILED}

    def count(ids, dataset, status):
        return sum(dataset[h]["status"] == status for h in ids)

    lines = [
        "# LoopInv 与 Spacer、Golem 的安全证明差距",
        "",
        f"主版本 E 为 [LoopInv `probe-first`](../portfolio/RESULTS.md)（`{run.COMMIT[:7]}`）。"
        "仅按 SHA-256 配对 [805 项开发集归档](../baseline/RESULTS.md)，不读最终留出集程序。"
        "下表中的证明均指安全结论，即 CHC 可满足。",
        "",
        "## 差多少",
        "",
        "| 对照 | 证明 | E 也证明 | 对照证明而 E 未证明 | E 证明而对照未证明 |",
        "|---|---:|---:|---:|---:|"]
    for name, ids in (("Spacer", s), ("Golem", g), ("交集", s & g), ("并集", s | g)):
        lines.append(line(name, len(ids), len(ids & ours), len(ids - ours), len(ours - ids)))
    lines += [
        "",
        f"E 证明 {len(ours)} 项，检出 {count(main, main, 'VIOLATED')} 项错误。"
        f"差集并集含 {len(gap)} 项，涉及 {families(gap)} 个划分组。"
        f"其中 {count(gap, main, 'TIMEOUT')} 项超时、{len(errors)} 项内存耗尽，"
        f"参考标签为 {sum(refs[h]=='sat_validated' for h in gap)} 项 sat_validated、"
        f"{sum(refs[h]=='sat' for h in gap)} 项 sat。还有 {count(set(main)-all_ids, main, 'TIMEOUT')} 项 E 超时且两款基线都未证明，不在本轮诊断中。",
        "",
        "两款基线沿用同一轮原生运行的耗时。Z3 4.15.4 使用 Spacer，Golem 0.10.0 配置为 "
        "`--engine spacer --validate`。两者有算法重叠，不能当作两个独立算法投票。",
        "",
        "| 基线 | 差集项 | 基线耗时中位数 / ms | 其中 2 秒内证明 |",
        "|---|---:|---:|---:|"]
    for m, ids in zip(models.EXTERNAL, (s - ours, g - ours)):
        times = [float(table[h][m]["elapsed_ms"]) for h in ids]
        lines.append(line(m, len(ids), med(times), sum(t <= 2000 for t in times)))
    lines += ["", "## 差距集中在哪里", "",
              "| 结构 | 开发集 | E 证明 | 至少一个基线证明 | 两者都证明而 E 未证 | 仅 Spacer 证明且 E 未证 | 仅 Golem 证明且 E 未证 | 差集合计 | 漏证占基线并集 |",
              "|---|---:|---:|---:|---:|---:|---:|---:|---:|"]
    for k, ids in groups.items():
        base_ids = {h for h in main if k == "all" or shape(front[h]) == k}
        n = len(base_ids & (s | g))
        lines.append(line(SHAPES[k], len(base_ids), len(base_ids & ours), n, len(ids & s & g),
                          len(ids - g), len(ids - s), len(ids), f"{len(ids)/n:.1%}"))
    lines += ["", "先按是否带位置标签分类，多关系程序的布尔参数不会重复计入单关系。"
              "所有差集输入均已通过前端导入。按数量看，带布尔状态的单关系程序占比最高。按基线已证明项中的漏证比例看，多关系程序最突出。",
              "", "| 程序族（前 10） | 差集 | 两者 | 仅 Spacer | 仅 Golem | 放宽时限证明 |",
              "|---|---:|---:|---:|---:|---:|"]
    for name, n in Counter(meta[h]["family"] for h in sorted(gap)).most_common(10):
        subset = {h for h in gap if meta[h]["family"] == name}
        lines.append(line(name, n, len(subset & s & g), len(subset - g), len(subset - s), len(subset & long)))
    lines += [
        "", "## E 在哪些地方丢了候选", "",
        "用冻结版本的 `syntax_atoms` 还原入口、出口、分支条件的候选。E 的 "
        "[符号析取](../../../loopinv/adaptive.py)每个槽位从入口和出口各选一个原子，默认至多三个槽位。"
        "下表统计去掉相同和重复方向后，没有任何可选组合的程序数。",
        "",
        "| 结构 | 初始式有布尔等式 | 入口原子为空 | 出口原子为空 | 条件原子为空 | 入口与出口无可选组合 |",
        "|---|---:|---:|---:|---:|---:|"]
    for k, ids in groups.items():
        lines.append(line(SHAPES[k], sum(hints[h]["bool_eq"] for h in ids),
                          *(sum(not hints[h][key] for h in ids)
                            for key in ("entry_atoms", "post_atoms", "guard_atoms", "symbolic_pairs"))))
    empty = {h for h in mixed if hints[h]["bool_eq"] and not hints[h]["entry_atoms"]
             and not hints[h]["guard_atoms"] and not hints[h]["symbolic_pairs"]}
    uses_guard = dropped("spacer", "guarded") | dropped("golem", "guarded")
    lines += [
        "", f"{len(empty)} 个混合程序出现同一个问题。[关系前端](../../../loopinv/relational.py)的 "
        "`_syntax` 只支持整数比较，遇到布尔等式时 `_hint` 退回 True，导致整个入口提示为空。"
        "这批输入也没有可用的条件原子。即使有出口原子，入口与出口的配对仍为空。"
        "完整 SMT 转移和校验语义保留，其他候选生成途径仍可使用。"
        f"其中 {len(empty & uses_guard)} 项至少有一份外部模型在删去简单布尔守卫子句后失效。"
        "这给出了一个可以直接修改并验证的候选生成环节。",
        "", "## 时间花在哪里", "",
        f"从 Git 提取冻结包，每项使用独立进程、匿名输入、10 秒、1 GiB，{workers} 个并行槽。"
        "计时复跑只包裹阶段入口。下表为首次 ICE 尝试的中位数，单位毫秒。选择含引导器和拟合，VC 含生成与检查。"
        "早期 BMC 暂停证明计时，但计入总时限。各列中位数不可相加。",
        "",
        "| 结构 | 样本 | 导入 | 初始化学习器 | 选择 | 反例精化 | VC | 早期 BMC | 首轮样本数 | 首轮限时退出 | 触发重试 | 转入末段 BMC | 末段中位耗时 |",
        "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|"]
    for k, ids in groups.items():
        aa = [p[h]["attempts"][0] for h in ids]
        fallback = [p[h]["fallback_ms"] for h in ids if "fallback_ms" in p[h]]
        lines.append(line(SHAPES[k], len(ids), med(p[h]["import_ms"] for h in ids),
                          *(med(a[f] for a in aa) for f in ("setup_ms", "select_ms", "refine_ms", "vc_ms",
                                                           "early_ms", "samples")),
                          sum(a["reason"] == "time budget exhausted" for a in aa),
                          sum(len(p[h]["attempts"]) == 2 for h in ids), len(fallback), med(fallback)))
    ready = sum(p[h]["attempts"][0]["ready"] for h in gap)
    late = sum("fallback_ms" in p[h] and p[h]["status"] == "OOM" for h in errors)
    lines += [
        "", f"{ready} 项完成学习器初始化。归档内存错误中有 {late} 项在复跑进入末段 BMC 后再次耗尽内存。"
        "末段只尝试找错误路径，对这批安全任务无法新建证明。不能由此推断对未知输入都应删除 BMC。",
        "", "### 把首轮证明上限从 2 秒调到 8 秒", "",
        "总时限不变，仅替换 `proof_limit`。E 的重试额度也由此计算。两组都允许按原策略提前停止或重试。"
        "表中新增和丢失相对于同批 E 计时复跑，原归档保持不变。",
        "",
        "| 结构 | E 复跑证明 | 放宽后证明 | 共同 | 新增 | 丢失 | 放宽后无完整首轮记录 |",
        "|---|---:|---:|---:|---:|---:|---:|"]
    for k, ids in groups.items():
        lines.append(line(SHAPES[k], len(ids & rerun), len(ids & long), len(ids & rerun & long),
                          len((ids & long) - rerun), len((ids & rerun) - long),
                          sum(not extended[h]["attempts"] for h in ids)))
    lines += [
        "", f"放宽后 {len(long)} 项证明来自 {families(long)} 个划分组，其中 "
        f"{sum(meta[h]['family']=='lustre/ticket3i' for h in long)} 项集中在 ticket3i，"
        f"{len(long & unary)} 项在全局一元边界内就有解。单次计时会波动。"
        "这里只复跑了漏证项，无法估计改变全局调度对已有证明和错误检出的净收益。",
        "", "## 是搜索慢，还是候选不够", "",
        "每种探针独立使用一次相同预算。以 False 开始，按初始和转移规则的反例删除所有与必需后继冲突的谓词。"
        "剩余合取蕴含该有限语言内任何可能的归纳解。若它仍允许坏状态，则该语言无解。"
        "若达到不动点，打印不变量并逐条重放原始 Horn 规则。超时单列。",
        "",
        "第一组取 `±x ≤ c`，常数仅来自 LoopInv 提取的有限集合。"
        "第二组按结构分别改为一元边界加任意两布尔位的禁配子句、按关系分别求一元边界、或同一常数集的整数八边形。"
        "这些语言只覆盖 E 候选的一部分。单独的归纳探针使用原始安全性质，检查所有更短初始前缀和任意连续 k 个安全状态到坏状态的转移，k 从 1 到 8。成功后换方向复核。",
        "",
        "| 结构 | 全局一元有解 | 全局一元无解 | 第二组有解 | 第二组无解 | 第二组未定 | k 步归纳成功 |",
        "|---|---:|---:|---:|---:|---:|---:|"]
    for k, ids in groups.items():
        no = count(ids, richer, "NO")
        lines.append(line(SHAPES[k], len(ids & unary), count(ids, bounds, "NO"),
                          len(ids & plus), no, len(ids - plus) - no, len(ids & depths)))
    steps = Counter(ind[h]["depth"] for h in depths)
    lines += [
        "", f"第二组在一元边界外找回 {len(plus-unary)} 项。"
        "例如 HOLA/01 和 HOLA/23 可用各程序位置独立的边界证明。"
        "纯布尔位两两约束没有额外解决混合程序。"
        f"短归纳成功的最小深度分布为 { '、'.join(f'k={k} 有 {n} 项' for k,n in sorted(steps.items())) or '无' }。"
        f"五种诊断成功集合的并集为 {len(set.union(*solved))} 项，"
        f"还有 {len(all_ids-set.union(*solved))} 项未被这些探针解决。各次预算独立，不能相加为正式成绩。",
        "", "## 原生模型能告诉我们什么", "",
        "只在原基线已报安全的输入上增设 `-model` 或 `--print-witness` 重新导出。"
        "先用原始声明参数重放逐条规则，再将导出的函数定义直接代入输入的原始 SMT-LIB 断言。"
        "两种检查均通过才计入下表。模型导出与分析在计时探针之外执行，未将原生模型提供给 E。",
        "",
        "| 基线 | 原报告证明 | 双重复核通过 | 未通过或无模型 |",
        "|---|---:|---:|---:|"]
    for m in models.EXTERNAL:
        n = sum(m in r for r in native.values())
        lines.append(line(m, n, len(ext[m]), n-len(ext[m])))
    lines += ["", f"至少有一份通过复核的外部模型覆盖 {len(set.union(*ext.values()))} 项。"
              "原始证明差集依照历史求解器回答定义，未通过的模型不改写该口径。"
              "下列断言从 1 开始编号，sat 表示原断言取反可满足。模型未通过并不能推出程序有错。", ""]
    for h, m, n in sorted(rejected):
        lines.append(f"- {m} · `{meta[h]['input']}` · {n['status']} · {n.get('original','—')}")
    lines += ["", "### 逐类删除合取项", "",
              "先用 Z3 简化每个关系的解释并拆开顶层合取。每次从完整模型中删去含某一特征的所有合取项。"
              "单元格为 **删除后核验失败的模型数 / 含该特征的模型数**，特征可以重叠。"
              "混合指同一项引用布尔与整数参数。简单守卫为一个布尔文字与一个整数比较的二元析取。多整数指至少两个整数参数，参数数按不同变量计。",
              "",
              "| 结构 | 基线 | 有效模型 | 非平凡关系数中位数 | 混合 | 简单守卫 | 多整数 | 含 or | 至少三个参数 |",
              "|---|---|---:|---:|---:|---:|---:|---:|---:|"]
    for k, ids in groups.items():
        for m in models.EXTERNAL:
            x = ids & ext[m]
            cells = []
            for feature in check.FEATURES:
                n = sum(bool(native[h][m][feature]) for h in x)
                cells.append(f"{len(x & dropped(m, feature))}/{n}" if n else "—")
            lines.append(line(SHAPES[k], m, len(x), med(native[h][m]["nontrivial"] for h in x), *cells))
    a, b = [mixed & dropped(m, "mixed") for m in models.EXTERNAL]
    strong = {h for h in a | b if bounds[h]["status"] == "NO"}
    lines += [
        "", f"在 {len(mixed)} 项单关系混合程序中，删去混合项后至少一份模型失效的有 {len(a|b)} 项，"
        f"两份同时失效的有 {len(a&b)} 项。在全部混合程序中有 {len(strong)} 项同时满足全局一元无解和至少一份模型依赖混合项。"
        "删除会破坏现有证书，不代表不存在形式不同的替代证明。"
        "例如一些 ticket3i 程序已有纯一元解，外部模型仍会使用混合项。",
        "", "## 建议的下一步", "",
        "1. 保留可解析的子式作为候选，部分提取的结果不参与完整性质替换。优先在混合程序生成布尔守卫下的整数界及差分。"
        "例如 `two_counters` 的 Spacer 模型包含 `x2 ∨ x0 > 1`，即当布尔位 x2 为假时 x0 至少为 2。"
        "先由状态和转移中的比较式、ICE 反例对筛选守卫与方向，再核验完整归纳条件。"
        "对照组保留原来的选择逻辑和预算。",
        "2. 多关系程序按控制位置维护局部候选，再尝试关系内的差分与带条件的不变量。"
        "优先看局部边界已判无解的子集，单列未定项。对纯整数单关系可优先试三变量线性关系和受限析取。",
        "3. 另做低成本一元淘汰与短归纳的消融。每次只加一种能力，回到 805 项统一 10 秒预算，"
        "同时追踪新增、丢失、错误检出与总开销。最终留出集继续封存。",
        "", "[逐项对照](comparison.csv) · [模型复核及删除实验](checks.json) · [原生模型](models.jsonl) · "
        "[E 复跑](probe-first.jsonl) · [放宽时限](long-proof.jsonl) · [一元](bounds.jsonl) · "
        "[结构扩展](relations.jsonl) · [短归纳](induction.jsonl)", ""]
    return "\n".join(lines)


def generated(inputs, native, hints):
    rows = list(paired(inputs, native, hints))
    return {"comparison.csv": old.csv_text(tuple(rows[0]), rows),
            "RESULTS.md": report(inputs, native, hints)}


def manifest(root):
    return "".join(f"{base.sha(root/name)}  {name}\n" for name in (*RAW, "checks.json", "hints.json", "comparison.csv", "RESULTS.md"))


def archive(source, dest, workers):
    if dest.exists() and any(dest.iterdir()):
        raise FileExistsError("choose an empty archive directory")
    inputs = load(source)
    native, hints = check.replay(source, inputs[0], inputs[-2], workers)
    dest.mkdir(parents=True, exist_ok=True)
    for f in RAW:
        shutil.copyfile(source/f, dest/f)
    (dest/"checks.json").write_text(json.dumps(native, indent=2, sort_keys=True)+"\n")
    (dest/"hints.json").write_text(json.dumps(hints, indent=2, sort_keys=True)+"\n")
    for name, text in generated(inputs, native, hints).items():
        (dest/name).write_text(text, encoding="utf-8")
    (dest/"SHA256SUMS").write_text(manifest(dest))


def audit(root, workers=0):
    inputs = load(root)
    gap, probes = inputs[0], inputs[-2]
    exports = check.load_models(root, gap)
    native = json.loads((root/"checks.json").read_text())
    hints = json.loads((root/"hints.json").read_text())
    if hints.keys() != gap.keys() or native.keys() != gap.keys() or any(native[h].keys() != exports[h].keys() for h in gap):
        raise ValueError("unpaired model checks")
    if (manifest(root) != (root/"SHA256SUMS").read_text()
            or any((root/f).read_text(encoding="utf-8") != text for f, text in generated(inputs, native, hints).items())):
        raise ValueError("archive or generated table mismatch")
    if workers and check.replay(root, gap, probes, workers) != (native, hints):
        raise ValueError("model replay changed")
    print(f"Audited {len(gap)} development inputs x {len(probes)} probes, {len(models.jobs(gap))} native exports")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", type=Path, default=run.ARCHIVE)
    parser.add_argument("--from-run", type=Path)
    parser.add_argument("--workers", type=int, default=6)
    parser.add_argument("--replay", action="store_true")
    args = parser.parse_args()
    if args.workers < 1:
        parser.error("invalid replay worker count")
    if args.from_run:
        archive(args.from_run, args.archive, args.workers)
    audit(args.archive, args.workers if args.replay else 0)
