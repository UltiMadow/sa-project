"""Pair, check and explain the residual development proof gap."""

import argparse
import csv
import json
import shutil
from collections import Counter
from pathlib import Path
from statistics import median

from . import chc_baseline as base, chc_native_gap as native, chc_report as old, chc_residual as run
from . import chc_residual_limits as limits, chc_residual_models as models, chc_residual_pairs as pairs
from . import chc_residual_samples as samples
from .chc_layers_report import line

MODES = (*run.MODES, *limits.MODES, "pairs")
LANG = ("bool_pairs", "two_guards", "thresholds", "triples", "arithmetic_or", "convex")
SHAPES = {"mixed": "单关系布尔与整数", "multi": "多关系", "integer": "单关系纯整数", "all": "合计"}
STOPS = {"inconsistent": "守卫库不一致", "rounds": "先达轮数上限", "time": "先达时间上限",
         "repair": "贪心选择失败", "other": "其他"}
BASE = ("sha256", "input", "family", "group", "owner", "shape", "reference", "int_slots", "bool_slots",
        "relation_count", "E", "spacer", "golem", "ice_dt", "spacer_ms", "golem_ms", "import_ms",
        "fallback_ms", "retries", "bottleneck", "axis_limited")
ATTEMPT = ("reason", "stop", "rounds", "guarded_rounds", "axes", "unary", "constants", "guards",
           "guarded_columns", "pos", "neg", "edges", "mask_ms", "select_ms", "vc_ms", "early_ms", "setup_ms")
LOCATION = ("cutpoints", "backward_rounds", "mask_columns", "mask_rounds", "mask_samples", "elapsed_ms", "stop", "viable")
FIELDS = (*BASE, *ATTEMPT, *("local_"+k for k in LOCATION), *("fit_"+k for k in LANG),
          *(m+"_"+k for m in MODES for k in ("status", "rounds", "fallback", "reason")),
          "pair_uses", *(m+"_"+k for m in ("spacer", "golem") for k in ("checked", *models.TAGS)))
RAW = tuple(m+".jsonl" for m in MODES)
FILES = (*RAW, "ablations.json", "comparison.csv", "RESULTS.md", "sources.json")


def first(row):
    return row["attempts"][0] if row.get("attempts") else {}


def stop(row):
    a = first(row)
    if a.get("fallback"):
        return a["fallback"]
    if a.get("reason") == "candidate round budget exhausted":
        return "rounds"
    return "time" if a.get("reason") == "time budget exhausted" else "other"


def local_stop(row):
    metric = row.get("location", {})
    if metric.get("stop") != "no hypothesis":
        return metric.get("stop", "not reached")
    if metric.get("viable") is False:
        return "inconsistent"
    return "rounds" if metric.get("mask_samples") == 128 else "repair"


def axis_limited(a):
    n = a["unary"] // 2
    # A guaranteed lower bound for the number of distinct available directions.
    return a["axes"] < 2*n + 6*n*(n-1)


def validate(row, mode):
    cap = 2000 if mode in ("profile", "rounds") else 8000
    rounds = 128 if mode in run.MODES else 512
    if (row["mode"] != mode or not 0 < row["elapsed_ms"] <= base.LIMIT_MS
            or row["status"] not in ("TIMEOUT", "OOM", "UNKNOWN", "PROVED")
            or (row["status"] == "PROVED") != bool(row.get("certificate"))
            or len(row["attempts"]) > 2 or first(row).get("cap_ms", 0) > cap
            or sum(a["rounds"] for a in row["attempts"]) > rounds):
        raise ValueError("invalid diagnostic result")
    if mode == "profile" and not first(row):
        raise ValueError("missing default trace")
    if row.get("bank"):
        b, a = row["bank"], first(row)
        if (mode != "profile" or len(b["axes"]) != a["axes"] or len(b["constants"]) != a["constants"]
                or len(b["bits"]) != a["bits"] or len(b["examples"]) != a["pos"]+a["neg"]+a["edges"]):
            raise ValueError("incomplete sample bank")


def load(root):
    gap, info, main, table = run.cohort()
    with (native.ARCHIVE/"comparison.csv").open(encoding="utf-8") as f:
        prior = {r["sha256"]: r for r in csv.DictReader(f) if r["sha256"] in gap}
    if set(prior) != set(gap) or any(prior[h]["owner"] != gap[h] for h in gap):
        raise ValueError("prior comparison mismatch")
    mixed = {h for h in gap if info[h]["shape"] == "mixed"}
    probes = {}
    workers = None
    for mode in MODES:
        cfg, *rows = map(json.loads, (root/(mode+".jsonl")).read_text().splitlines())
        if workers is None:
            workers = cfg["workers"]
        if mode == "pairs":
            expected = pairs.config(root, workers)
            ids = pairs.conflicts(probes["profile"])
        elif mode in limits.MODES:
            expected, ids = limits.config(mode, workers), mixed
        else:
            expected, ids = run.config(mode, workers), gap
        if expected != cfg or [row["sha256"] for row in rows] != sorted(ids):
            raise ValueError("incorrect task list or config "+mode)
        for row in rows:
            validate(row, mode)
            if mode == "profile" and ("bank" in row) != (row["sha256"] in mixed):
                raise ValueError("unexpected mixed-program profile")
        probes[mode] = {r["sha256"]: r for r in rows}
    return gap, info, main, table, prior, probes, workers


def comparison(inputs, ablations):
    gap, info, main, table, prior, probes, _ = inputs
    for h in sorted(gap):
        program, source = info[h], prior[h]
        trace = probes["profile"][h]
        a = first(trace)
        row = {k: source[k] for k in BASE if k in source}
        row.update(owner=gap[h], shape=program["shape"], E=main[h]["status"],
                   import_ms=trace.get("import_ms",""), fallback_ms=trace.get("fallback_ms",""),
                   retries=len(trace["attempts"])-1,
                   bottleneck=stop(trace) if "bank" in trace else local_stop(trace),
                   axis_limited=int(axis_limited(a)) if "bank" in trace else "")
        row.update({k: a.get(k, "") for k in ATTEMPT})
        row.update({"local_"+k: trace.get("location", {}).get(k, "") for k in LOCATION})
        if h in probes["pairs"]:
            result = samples.expand(trace["bank"])
            row.update({"fit_"+k: int(result[k]) for k in LANG})
            row["pair_uses"] = first(probes["pairs"][h]).get("extra_used", "")
        for mode in MODES:
            d = probes[mode].get(h, {})
            row[mode+"_status"] = d.get("status", "")
            row.update({mode+"_"+k: first(d).get(k, "") for k in ("rounds", "fallback", "reason")})
        for m in ("spacer", "golem"):
            row[m+"_checked"] = int(m in ablations[h])
            for k in models.TAGS:
                row[m+"_"+k] = ablations[h].get(m, {}).get(k, "")
        yield {k: row.get(k, "") for k in FIELDS}


def med(rows, key):
    vals = [float(r[key]) for r in rows if r[key] != ""]
    return f"{median(vals):.1f}" if vals else "—"


def dependent(row, k):
    return any(row[m+"_"+k] in ("init","step","bad") for m in ("spacer","golem"))


def render(inputs, rows, ablations):
    gap, info, main, table, prior, probes, workers = inputs
    mixed = [r for r in rows if r["shape"] == "mixed"]
    subset = [r for r in mixed if r["bottleneck"] == "inconsistent"]
    families = ("lustre/dragon", "lustre/firefly")
    large = [r for r in mixed if r["family"] in families]
    def wins(mode, group):
        return {r["sha256"] for r in group if r[mode+"_status"] == "PROVED"}

    def groups(items):
        for k, name in SHAPES.items():
            yield name, [r for r in items if r["shape"] == k or k == "all"]

    controls = wins("both", subset)
    expanded = wins("pairs", subset)
    any_win = set.union(*(wins(m, rows) for m in MODES))
    unique = len({r["group"] for r in rows})
    out = ["# LoopInv 按位置学习不变量后仍未覆盖的 141 个安全证明", "",
           "[逐程序诊断表](comparison.csv) · [原 E 结果](../locations/RESULTS.md) · [证书删除记录](ablations.json) · [版本与摘要](sources.json)", "",
           f"主版本为 `location-masks`（`{run.COMMIT[:7]}`）。在原 805 项开发集内重新取 Spacer 或 Golem "
           f"已证明而 E 未证明的输入，按 SHA-256 与历史差集交叉核对，得到相同的 141 项，来自 {unique} 个划分组。"
           "基线来自原轮次，Golem 也使用 Spacer 引擎，二者存在算法重叠。最终留出集未运行。", "",
           f"五组诊断合计 {sum(map(len, probes.values()))} 次独立运行，成功集合去重后覆盖 {len(any_win)} 项，"
           f"仍有 {len(rows)-len(any_win)} 项未覆盖。各次预算独立，E 的正式成绩仍为 315 个证明。"
           "这批程序只含历史漏证，无法评估改动对已解决程序及错误检出的影响。", "",
           "## 1. 差集由哪些程序组成", "",
           "| 结构 | 两者都证明 | 仅 Spacer | 仅 Golem | 合计 | E 超时 | E 内存不足 | ICE-DT 已证明 |",
           "|---|---:|---:|---:|---:|---:|---:|---:|"]
    for name, group in groups(rows):
        c = Counter(r["owner"] for r in group)
        out.append(line(name, c["spacer+golem"], c["spacer"], c["golem"], len(group),
                        sum(r["E"]=="TIMEOUT" for r in group),
                        sum(old.reason(main[r["sha256"]])=="内存不足" for r in group),
                        sum(r["ice_dt"]=="PROVED" for r in group)))
    labels = Counter(r["reference"] for r in rows)
    out += ["", f"参考标签中有 {labels['sat_validated']} 项 sat_validated 和 {labels['sat']} 项 sat。"
            "E 的差集按原始求解器结论定义。后文分析外部证书时另行剔除未通过独立核验的模型。", "",
            "## 2. 冻结 E 的默认运行轨迹", "",
            f"每项独立进程、10 秒、1 GiB、{workers} 个并行槽。计时探针记录实际导入、首轮学习与末段 BMC。"
            "初始化、选择与 VC 统计均取第一次 ICE 尝试，选择包含位集选择。末段计时从进入回退过程到进程结束。"
            "各列为毫秒中位数，列之间不可直接相加。", "",
            "| 结构 | 导入 | 初始化学习器 | 选择 | 其中守卫选择 | VC 构造与检查 | 早期 BMC | 重试项 | 进入末段 | 末段耗时 |",
            "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|"]
    for name, group in groups(rows):
        out.append(line(name, *(med(group,k) for k in ("import_ms","setup_ms","select_ms","mask_ms","vc_ms","early_ms")),
                        sum(r["retries"] for r in group), sum(r["fallback_ms"] != "" for r in group), med(group,"fallback_ms")))
    out += ["", "后段 BMC 搜索可达错误路径，无法在这些安全任务上补出证明。调整时间分配会同时影响未知输入上的证伪能力。", "",
            "## 3. 97 个单关系布尔混合程序", "",
            "当前守卫位集包含布尔文字、无条件线性界、一个布尔文字触发的整数界。各列按合取组合。"
            "先按守卫选择是否放弃分类，再看第一次 ICE 的停止原因。无一致合取只针对该次有限位集与已收集样本，"
            "随后仍可转回普通 ICE。先达到轮数或时间上限不能推出模板无解。", "",
            "| 首次瓶颈 | 项数 | 中位布尔位 | 中位整数槽 | 中位列数 | 守卫轮数 | 正例 | 负例 | 蕴含 | 守卫选择 ms | VC ms |",
            "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|"]
    for k, name in STOPS.items():
        group = [r for r in mixed if r["bottleneck"] == k]
        if group:
            out.append(line(name, len(group), *(med(group,s) for s in ("bool_slots","int_slots","guarded_columns",
                            "guarded_rounds","pos","neg","edges","mask_ms","vc_ms"))))
    out += ["", "程序族按规模排序。列数上限和方向上限会限制大程序的候选覆盖。表中“方向未全”表示实际方向数小于"
            "一元方向加所有小系数二元方向的数量，仅为覆盖不完整的充分条件，无法确定被删掉的方向是否必要。", "",
            "| 程序族 | 数量 | 轮数 | 时间 | 库不一致 | 方向未全 | 放宽两项后证明 |",
            "|---|---:|---:|---:|---:|---:|---:|"]
    for fam, n in Counter(r["family"] for r in mixed).most_common():
        group = [r for r in mixed if r["family"]==fam]
        c = Counter(r["bottleneck"] for r in group)
        out.append(line(fam,n,c["rounds"],c["time"],c["inconsistent"],sum(r["axis_limited"] for r in group),
                        len(wins("both", group))))
    out += ["", "### 时间与轮数分别改变了什么", "",
            "固定 10 秒外部时限。首轮 2 秒沿用默认调度，上调时将首轮上限设为 8 秒，重试额仍按既有策略计算。"
            "首轮上限以外还有早期 BMC 等暂停开销。只改轮数时使用相同的默认时间策略。"
            "证明与超时为最终结果，后三列是首轮的过程记录。转到普通 ICE 后仍可证明，不能将这些列相加。", "",
            "| 首轮上限 | 总轮数上限 | 项数 | 证明 | 超时 | 放弃守卫后转普通 ICE | 轮数先到 | 时间先到 |",
            "|---|---:|---:|---:|---:|---:|---:|---:|"]
    for m in MODES[:-1]:
        c = Counter(stop(probes[m][r["sha256"]]) for r in mixed)
        out.append(line("2 秒" if m in ("profile","rounds") else "8 秒",128 if m in run.MODES else 512, len(mixed),
                        len(wins(m,mixed)),sum(r[m+"_status"]=="TIMEOUT" for r in mixed),
                        c["inconsistent"]+c["repair"],c["rounds"],c["time"]))
    end = Counter(stop(probes["both"][r["sha256"]]) for r in mixed)
    out += ["", f"放宽两项后的守卫回退里，{end['inconsistent']} 项已不存在一致合取，{end['repair']} 项仍有可行列但"
            f"贪心选择未能在子句上限内完成。DRAGON 和 FIREFLY 合计 {len(large)} 项，其中 "
            f"{sum(stop(probes['both'][r['sha256']])=='time' for r in large)} 项仍先耗尽证明时间。"
            "只延长前段时间会让部分程序转而撞上轮数上限。", "",
            "同时放宽两项后，按默认实验的首个瓶颈逐程序追踪。先计最终证明，余下程序按守卫阶段的退出原因分列。", "",
            "| 默认首个瓶颈 | 总数 | 证明 | 仍未证且库冲突 | 仍未证且贪心失败 | 仍未证且时间先到 | 其他 |",
            "|---|---:|---:|---:|---:|---:|---:|"]
    for k, label in STOPS.items():
        group = [r for r in mixed if r["bottleneck"] == k]
        if group:
            missing = Counter(stop(probes["both"][r["sha256"]]) for r in group if r["both_status"]!="PROVED")
            out.append(line(label,len(group),len(wins("both",group)),missing["inconsistent"],missing["repair"],
                            missing["time"],missing["other"]+missing["rounds"]))
    out += ["",
            "| 有至少一次证明的输入 | 2 秒 128 轮 | 8 秒 128 轮 | 2 秒 512 轮 | 8 秒 512 轮 | 双守卫 |",
            "|---|---|---|---|---|---|"]
    for r in sorted(rows,key=lambda r:r["input"]):
        if r["sha256"] in any_win:
            out.append(line("`"+r["input"]+"`", *(r[m+"_status"] or "—" for m in MODES)))

    out += ["", "### 哪些扩展能拟合已经见过的反例", "",
            f"只选默认首轮守卫库冲突的 {len(subset)} 项。先独立按列重建拒绝集合。从正例出发，删掉拒绝必收点的列。"
            "若没有剩余列能排除某个蕴含前件，就必须接纳后件，直到不动点。若某个负例仍不能排除，"
            "即使选上所有剩余列也无解。放宽实验不设 24 子句的贪心选择上限，只回答样本可分性。", "",
            "| 相对原库单独改变一项 | 能拟合 | 仍冲突 |",
            "|---|---:|---:|", line("原库复核", 0, len(subset))]
    for k, name in zip(LANG, ("允许两个布尔文字的析取", "允许两个布尔位同时守卫一个线性界",
                              "原方向允许任意整数阈值", "补全三个整数变量、各系数为 ±1 的方向",
                              "允许两个原有无守卫整数界的析取", "按完整布尔赋值分别取任意线性合取"), strict=True):
        count = sum(r["fit_"+k] for r in subset)
        out.append(line(name,count,len(subset)-count))
    c = Counter(stop(d) for d in probes["pairs"].values())
    out += ["", "各行覆盖可能重叠。阈值按有限样本上全部不同切分枚举。最后一行通过有理凸包成员检查传播必收点，"
            "允许不同布尔赋值有独立的线性合取。该行是表达能力上界。", "",
            "### 在完整程序上重新搜索", "",
            "仅在相同冲突子集上启动独立进程，预算为 8 秒首轮、512 轮、外部 10 秒。在原库各层都失败后，"
            "再允许形如 `(b₁=v₁ ∧ b₂=v₂) ⇒ a·x≤c` 的子句。方向、常数、贪心策略、最终验证和回退流程保持一致。"
            "每次从原程序重新获取反例，没有把存档样本或外部模型提供给求解器。", "",
            "| 输入数 | 同预算原库证明 | 双守卫证明 | 保留 | 新增 | 丢失 | 仍不一致 | 贪心失败 | 时间先到 |",
            "|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
            line(len(subset),len(controls),len(expanded),len(controls&expanded),len(expanded-controls),
                 len(controls-expanded),c["inconsistent"],c["repair"],c["time"]), "",
            "样本一致只保证通过已见样本。后续验证可能再次产生无法区分的反例。"
            "例如首批归档的 `nested.c_000.smt2` 新增证明含 `(x1=0 ∧ x2=0) ⇒ x5≥1`，"
            "另一个成功项 `two_counters` 在同预算对照中也已成功。", "",
            "## 4. 其余 44 项的位置搜索", "",
            "| 结构 | 数量 | 剩余位置中位数 | 位集轮数中位数 | 位置阶段 ms | 库不一致 | 轮数上限 | 时限 | 公式过大 | 放宽首轮后证明 |",
            "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|"]
    for shape in ("multi","integer"):
        group = [r for r in rows if r["shape"]==shape]
        c = Counter(r["bottleneck"] for r in group)
        out.append(line(SHAPES[shape],len(group),*(med(group,k) for k in
                        ("local_cutpoints","local_mask_rounds","local_elapsed_ms")),c["inconsistent"],
                        c["rounds"],c["time budget exhausted"],c["large location formula"],len(wins("long",group))))
    out += ["", "这里的轮数上限是位置阶段独立的 128 轮。库不一致表示固定的局部候选无法同时满足已见的跨位置样本。"
            "只上调普通 ICE 的证明时限可能挤压后续位置搜索时间。公式过大表示还原时超过表达式树上限，"
            "没有通过最终检查，不能计为已经证明。", "",
            "## 5. 外部证明使用了哪些子句", "",
            f"复用之前双重核验通过的 {sum(len(a) for a in ablations.values())} 份 Spacer 或 Golem 原生模型。"
            "先在冻结 E 上重新检查原始 Horn 规则，再按关系拆开简化后的顶层合取，每次仅删除含指定特征的一类合取项。"
            "下表按输入去重，计入至少一份模型删除后出现初始化、归纳或安全反例的程序。各列可重叠，"
            "既有模型失效不排除存在形式不同的替代证明。", "",
            "| 程序集合 | 全部 | 有通过核验模型 | 多位纯布尔 | 多布尔位混合 | 多算术比较析取 | 单比较含 ≥3 个整数变量 | 整数不等于 |",
            "|---|---:|---:|---:|---:|---:|---:|---:|"]
    for name, group in (*groups(rows),("其中 DRAGON 与 FIREFLY",large),("其中默认守卫库冲突",subset)):
        out.append(line(name,len(group),sum(bool(ablations[r["sha256"]]) for r in group),
                        *(sum(dependent(r,k) for r in group) for k in models.TAGS)))
    out += ["", "多位纯布尔指一个合取项只引用布尔参数且至少两位。多布尔位混合指同一项含多个布尔参数及整数参数。"
            "多算术比较析取指一个 or 直接含至少两个整数比较或其否定，可以同时出现布尔文字。"
            "系数和变量名以化简后的关系参数为准。逐项记录中空格表示未出现或无模型，pass 表示删除后仍成立。", "",
            "## 优先级与解释", "",
            "1. DRAGON 与 FIREFLY 有大量候选，但每轮仍只能选出少量合取项。首轮时间和轮数一起放宽后仍未恢复。"
            "优先尝试由冲突反例筛选的两个算术比较的析取，并按性质关联度选择方向。"
            "例如 DRAGON_5_e2_3018_e2_936 的 Spacer 证书包含 `¬x0 ∨ x21<1 ∨ x23<2`，一个布尔守卫下有两个可选的整数界。",
            "2. 已冲突的小程序优先试布尔位间的约束与按需引入第二个守卫。"
            "一开始展开所有布尔对会增加列数。需要用新反例和原始规则检验，不能用样本拟合率预测新增证明数。",
            "3. 把有希望继续收敛的任务与已经证实库冲突的任务分开调度。"
            "对多关系和纯整数任务，先检查局部析取和多变量方向，再单独处理证书还原体积。", "",
            "上述方向均为后续实验建议。本次未修改 LoopInv 求解器，未用这些专项结果替换 E 的正式成绩。", "",
            "## 归档说明", "",
            "[默认轨迹](profile.jsonl) · [只放宽时间](long.jsonl) · [只放宽轮数](rounds.jsonl) · "
            "[同时放宽](both.jsonl) · [双守卫](pairs.jsonl) · [SHA-256](SHA256SUMS)", "",
            "comparison.csv 中原始 E 列保留 ERROR，具体内存原因见原归档。bottleneck 对混合程序取首轮守卫退出原因，"
            "对其他程序取位置搜索退出原因。fit_* 为样本测试，1 表示可分，0 表示不可分，空白表示未测。"
            "各模式 status 是整个进程的判定，reason 是首轮 ICE 的结果。pair_uses 是额外列被解码的累计次数。", ""]
    return "\n".join(out)


def sources():
    files = [Path(p.__file__) for p in (run,limits,pairs,models,samples)] + [
        native.ARCHIVE/k for k in ("models.jsonl","checks.json","comparison.csv")]
    return json.dumps(dict(commit=run.COMMIT, solver_sha256=run.SOURCE,
                           inputs={str(p.relative_to(run.ROOT)):base.sha(p) for p in files}),
                      indent=2,sort_keys=True)+"\n"


def manifest(root):
    return "".join(f"{base.sha(root/f)}  {f}\n" for f in FILES)


def generated(inputs, ablations):
    expected = models.checked_exports(inputs[0])
    if ({h: set(d) for h,d in ablations.items()} != {h: set(d) for h,d in expected.items()}
            or any(k not in models.TAGS or v not in ("init","bad","step","pass","unknown")
                   for group in ablations.values() for item in group.values() for k,v in item.items())):
        raise ValueError("unpaired model ablations")
    rows = list(comparison(inputs,ablations))
    return {"comparison.csv":old.csv_text(FIELDS,rows), "RESULTS.md":render(inputs,rows,ablations),
            "sources.json":sources()}


def archive(root, dest, workers):
    if dest.exists() and any(dest.iterdir()):
        raise FileExistsError("choose an empty directory")
    inputs = load(root)
    ablations = models.replay(inputs[0],inputs[5],workers)
    outputs = generated(inputs, ablations)
    dest.mkdir(exist_ok=True,parents=True)
    for name in RAW:
        shutil.copyfile(root/name,dest/name)
    (dest/"ablations.json").write_text(json.dumps(ablations,indent=2,sort_keys=True)+"\n")
    for name, text in outputs.items():
        (dest/name).write_text(text,encoding="utf-8")
    (dest/"SHA256SUMS").write_text(manifest(dest))


def audit(root, workers=0):
    inputs = load(root)
    ablations = json.loads((root/"ablations.json").read_text())
    outputs = generated(inputs, ablations)
    if (manifest(root) != (root/"SHA256SUMS").read_text()
            or any((root/k).read_text(encoding="utf-8") != text for k,text in outputs.items())):
        raise ValueError("incorrect residual gap archive")
    if workers and models.replay(inputs[0],inputs[5],workers) != ablations:
        raise ValueError("ablation replay changed")
    print("Audited",len(inputs[0]),"development cases,",sum(map(len,inputs[5].values())),
          "diagnostics and",sum(map(len,ablations.values())),"models")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", type=Path, default=run.ARCHIVE)
    parser.add_argument("--from-run", type=Path)
    parser.add_argument("--replay", action="store_true")
    parser.add_argument("--workers", type=int, default=8)
    args = parser.parse_args()
    if args.workers < 1:
        parser.error("workers must be positive")
    if args.from_run:
        archive(args.from_run, args.archive, args.workers)
    audit(args.archive, args.workers if args.replay else 0)
