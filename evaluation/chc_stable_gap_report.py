"""Build and audit the post-stability proof-gap tables. Offline by default."""

from __future__ import annotations

import argparse
import json
import shutil
from collections import Counter
from pathlib import Path
from statistics import median

from . import chc_baseline as base, chc_report as old, chc_stable_evidence as ev
from . import chc_ranked, chc_layers
from . import chc_stable_gap as run, chc_stable_samples as samples
from .chc_layers_report import line
from .chc_residual_models import TAGS

RAW = tuple(m+".jsonl" for m in ev.MODES) + ("evidence.json", "rechecks.jsonl")
METHODS = ("spacer", "golem")
SHAPES = {"mixed": "单关系布尔混合", "multi": "多关系", "integer": "单关系纯整数"}
CAUSES = {"time": "阶段时间", "greedy": "贪心上限", "conflict": "候选冲突",
          "rounds": "轮数上限", "certificate": "证书还原", "proved": "复跑获证", "other": "其他"}
LABELS = {"profile": "默认诊断", "time": "仅追加时间", "rounds": "仅追加轮数", "both": "时间和轮数",
          "cap": "子句上限 96", "trim": "上限 96 再删冗余", "local_or": "位置内析取", "direct": "直接进入析取"}
FITS = ("selected", "kept", "or", "cuts", "triples", "mod", "convex", "three_bits", "guarded_or")


def wins(rows):
    return {h for h, r in rows.items() if r["status"] == "PROVED"}


def med(nums):
    values = [float(n) for n in nums if n != "" and n is not None]
    return f"{median(values):.1f}" if values else "—"


def needed(evidence, tag):
    return any(m.get(tag) in ("init", "step", "bad") for m in evidence["models"].values())


def checks_for(rows, h, mode):
    return [r for r in rows if r["sha256"] == h and r["mode"] == mode]


def check_trials(probes, rows):
    expected = Counter((h, mode, t+1) for h, mode in ev.schedule(probes) for t in range(ev.TRIALS))
    if expected != Counter((r["sha256"], r["mode"], r["trial"]) for r in rows):
        raise ValueError("missing or duplicated paired check")
    for row in rows:
        ev.validate(row)


def load(folder):
    gap, info, main, table = run.cohort()
    workers, probes = ev.read(folder, gap)
    cfg, *checks = map(json.loads, (folder/"rechecks.jsonl").read_text().splitlines())
    if cfg != ev.sources(cfg["workers"]):
        raise ValueError("recheck settings or input changed")
    check_trials(probes, checks)
    evidence = json.loads((folder/"evidence.json").read_text())
    if set(evidence) != set(gap):
        raise ValueError("missing program evidence")
    exports = ev.models.checked_exports(gap)
    for h, row in evidence.items():
        n = sum(h in wins(probes[m]) for m in probes) + sum(
            c["sha256"] == h and c["status"] == "PROVED" for c in checks)
        if n != row["certificates"] or set(row["models"]) != set(exports[h]):
            raise ValueError("incomplete witness record")
        for tags in row["models"].values():
            if not set(tags) <= set(TAGS) or not set(tags.values()) <= {"pass", "unknown", "init", "step", "bad"}:
                raise ValueError("unknown ablation outcome")
        phase = samples.cause(probes["profile"][h])
        if bool(row["fit"]) != (phase in ("conflict", "greedy")):
            raise ValueError("missing offline diagnosis")
    return gap, info, main, table, probes, checks, evidence, workers, cfg["workers"]


def comparison(gap, info, main, table, probes, checks, evidence):
    for h in sorted(gap):
        x = probes["profile"][h]
        p, loc, timer = (x.get(k, {}) for k in ("pair", "location", "timings"))
        first = x["attempts"][0] if x["attempts"] else {}
        fit = evidence[h]["fit"]
        row = dict(sha256=h, input=info[h]["input"], family=info[h]["family"], group=info[h]["group"],
                   shape=info[h]["shape"], owner=gap[h], main=main[h]["status"], main_ms=main[h]["elapsed_ms"],
                   cause=samples.cause(x), first_ice=first.get("reason", ""), first_rounds=first.get("rounds",""),
                   import_ms=x.get("import_ms",""), fallback_ms=x.get("fallback_ms",""),
                   location_exit=samples.location(loc), separator_exit=samples.separator(p),
                   focus_trials=json.dumps(p.get("trials", [])), reached_pairs=int(bool(p.get("expanded_rounds"))))
        for m in (*METHODS,"ice-dt"):
            row[m], row[m+"_ms"] = table[h][m]["status"], table[h][m]["elapsed_ms"]
        for key in ("guard_select", "separate", "local_select", "compress", "backward", "cert"):
            row[key+"_ms"] = timer.get(key, "")
        for key in ("cutpoints","stop","backward_stop","backward_rounds","mask_rounds","mask_columns","elapsed_ms"):
            row["local_"+key] = loc.get(key, "")
        for key in ("rounds","stop","expanded_rounds","rows_scanned","seed_samples","added","elapsed_ms"):
            row["pair_"+key] = p.get(key, "")
        for k in FITS:
            row["fit_"+k] = int(fit[k]) if fit.get(k) is not None else ""
        for m in METHODS:
            row[m+"_checked"] = int(m in evidence[h]["models"])
            for k in TAGS:
                row[m+"_"+k] = evidence[h]["models"].get(m,{}).get(k,"")
        for m, rows in probes.items():
            result = rows.get(h,{})
            row[m+"_status"] = result.get("status","")
            row[m+"_reason"] = result.get("reason","")
            trial = checks_for(checks,h,m)
            row[m+"_repeats"] = sum(c["status"]=="PROVED" for c in trial) if trial else ""
        yield row


def render(gap, info, main, table, probes, checks, evidence, workers, repeats):
    ids = set(gap)
    profile = probes["profile"]
    cases = list(comparison(gap, info, main, table, probes, checks, evidence))
    groups = {k: {h for h in ids if info[h]["shape"] == k} for k in SHAPES}
    mixed, multi, integer = (groups[k] for k in ("mixed","multi","integer"))
    cohorts = [(SHAPES[k], g) for k,g in groups.items()] + [("合计", ids)]
    ours = wins(main)
    spacer, golem = ({h for h in table if table[h][m]["status"]=="PROVED"} for m in METHODS)
    native = spacer | golem
    previous = {r["sha256"]: r for r in old.read_table(chc_ranked.ARCHIVE/"ranked-or.csv", chc_layers.FIELDS)}
    if set(previous) != set(main):
        raise ValueError("unpaired D reference")
    prior = native - wins(previous)
    wins_any = set().union(*(wins(rows) for rows in probes.values()))
    by_cause = lambda key: {r["sha256"] for r in cases if r["cause"] == key}
    lines = ["# CHC-COMP 2026 LIA-Lin 开发集的剩余证明差集", "",
             f"冻结 `stable-or`（{run.COMMIT[:7]}）在 805 项中证明 {len(ours)} 项。"
             f"Spacer 或 Golem 已证明、E 尚未证明的有 **{len(gap)} 项**，来自 {len({info[h]['group'] for h in gap})} 个划分组。"
             f"与 D 归档的 {len(prior)} 项相比，移出 {len(prior-ids)} 项，新增 {len(ids-prior)} 项。", "",
             "[逐程序表](comparison.csv) · [正式 E](../stability/RESULTS.md) · [外部基线](../baseline/RESULTS.md) · "
             "[默认轨迹及样本](profile.jsonl) · [离线证据](evidence.json) · [配对复测](rechecks.jsonl)", "",
             "## 1. 按输入摘要配对的正式结果", "",
             "外部基线沿用既有 805 项原始记录。Golem 使用其 Spacer 引擎，两者存在算法重叠。"
             "同一程序由两者证明只计一次。下文仅处理开发集，最终留出集未运行。", "",
             "| 对照 | 获证 | 与 E 共同证明 | 对照有而 E 无 | E 有而对照无 |",
             "|---|---:|---:|---:|---:|"]
    for label, group in (("Spacer",spacer),("Golem",golem),("两者并集",native)):
        lines.append(line(label,len(group),len(ours&group),len(group-ours),len(ours-group)))
    lines += ["", "| 结构 | 两者均证明 | 仅 Spacer | 仅 Golem | 合计 | E 超时 | ICE-DT 获证 |",
              "|---|---:|---:|---:|---:|---:|---:|"]
    for label, group in cohorts:
        lines.append(line(label, len(group & spacer & golem), len((group & spacer)-golem),
                          len((group & golem)-spacer), len(group),
                          sum(main[h]["status"]=="TIMEOUT" for h in group),
                          sum(table[h]["ice-dt"]["status"]=="PROVED" for h in group)))
    lines += ["", "## 2. 默认复跑最后一个证明阶段", "",
              "每行互斥。单关系取追加析取搜索，多关系取位置搜索。局部时间包括内部 SMT 超时。"
              "贪心上限表示闭包仍可分但默认选择器放弃。候选冲突表示在固定有限库上即使不限合取长度也无法满足已见 ICE 样本。"
              "达到时间或轮数上限无法推出候选冲突。", "",
              line("结构", *CAUSES.values()), line("---", *(["---:"]*len(CAUSES)))]
    for label, group in cohorts:
        counts = Counter(samples.cause(profile[h]) for h in group)
        lines.append(line(label, *(counts[k] for k in CAUSES)))
    lines += ["", "| 组别 | 导入 ms | 位置阶段 ms | 追加析取阶段 ms | 进入末段 BMC | 末段耗时 ms |",
              "|---|---:|---:|---:|---:|---:|"]
    for label, group in cohorts:
        rows = [r for r in cases if r["sha256"] in group]
        lines.append(line(label, *(med(r[k] for r in rows) for k in ("import_ms","local_elapsed_ms","pair_elapsed_ms")),
                          sum(r["fallback_ms"] != "" for r in rows), med(r["fallback_ms"] for r in rows)))
    lines += ["", "各列分别取中位数，空白阶段不参加中位数计算。末段时间自进入错误路径搜索起至进程结束。"
              "在这批外部已证明安全的程序中，末段 BMC 不会补出证明。实际输入并无安全标签，因此重分配时仍需检查错误检出。", ""]
    lines += ["## 3. 单关系布尔混合", "",
              "| 程序族 | 规模 | 时间 | 贪心上限 | 候选冲突 | 未完成一次扩展选择 |",
              "|---|---:|---:|---:|---:|---:|"]
    families = Counter(info[h]["family"] for h in mixed)
    direct = set(probes["direct"])
    for family in sorted(families, key=lambda f: (-families[f], f)):
        group = {h for h in mixed if info[h]["family"] == family}
        lines.append(line(family, len(group), *(len(group & by_cause(k)) for k in ("time","greedy","conflict")),
                          len(direct & group)))
    expanded = (by_cause("time") & mixed) - direct
    failed = sum([t[-1] for t in profile[h]["pair"]["trials"]] == ["property","property"] for h in mixed)
    lines += ["", f"在 {len(mixed)} 项中，{failed} 项在有守卫和无守卫的两个紧凑模板中都遇到必须接纳却违反安全条件的点，"
              "该轮只放宽现有合取已无法恢复。这些点可能来自不可达前件，不能当作真实反例。", "",
              f"时间组中 {len(direct)} 项未完成一次扩展选择。继续拟合原守卫的中位耗时 "
              f"{med(profile[h]['timings'].get('guard_select',0) for h in direct)} ms。另 {len(expanded)} 项已进入扩展选择，"
              f"析取选择中位耗时 {med(profile[h]['timings'].get('separate',0) for h in expanded)} ms。"
              "跳过原守卫续搜仍需重新检验整套候选，结果见 direct 对照。", "",
              "## 4. 有限样本上的瓶颈检验", "",
              "按每个程序实际出现的方向、阈值和正负例、蕴含边重建拒绝集合。若所有可用子句都不能拒绝某个蕴含前件，"
              "后件必须被接纳。逐步删掉冲突子句，直到闭包稳定。以下结果只表示满足这些样本，不保证归纳成立。", ""]
    greedy = by_cause("greedy")
    sizes = [evidence[h]["fit"] for h in greedy]
    counts = [r["selected"] for r in sizes if r["selected"] is not None]
    if counts:
        lines += [f"- 贪心选择受限的 {len(greedy)} 项中，{len(counts)} 项将选择上限从 24 放宽到 96 后找到一致合取，"
                  f"实际长度 {min(counts)} 至 {max(counts)}。按反序逐条删除冗余子句后，"
                  f"{sum(v['kept'] is not None and v['kept']<=24 for v in sizes)} 项落回 24 条以内。"
                  "删除过程始终保留正例、负例和蕴含约束，不保证合取最短。"]
    loc = by_cause("conflict") & multi
    linear = by_cause("conflict") & (mixed | integer)
    lines += ["- 多关系按程序位置分别建库，保留局部候选及仿射等式。单关系按完整的追加析取库建模。"
              "每个扩展分别从对应原库出发，结果可以重叠。", "",
              "| 冲突子集 | 数量 | 原库 | 原方向任意阈值 | 三变量 ±1 方向 | 一元模 2 至 8 | 位置内双界析取 | 三布尔文字 | 单守卫双界析取 |",
              "|---|---:|---:|---:|---:|---:|---:|---:|---:|"]
    for label, group in (("多关系",loc), ("布尔混合",linear & mixed), ("纯整数",linear & integer)):
        def fit(key):
            values = [evidence[h]["fit"][key] for h in group if key in evidence[h]["fit"]]
            return sum(values) if values else "—"
        lines.append(line(label, len(group), 0, *(fit(k) for k in ("cuts","triples","mod","or","three_bits","guarded_or"))))
    failed_hull = sorted(info[h]["input"] for h in loc if not evidence[h]["fit"]["convex"])
    qe = sum("elimination" in profile[h]["location"].get("backward_stop","") for h in multi)
    lines += ["", f"多关系中有 {qe} 项逆向阶段记录到量词消去失败或残留量词，先前阶段的失败与最终分类有重叠。"
              f"允许每个位置使用任意线性合取时，有 {len(loc)-len(failed_hull)}/{len(loc)} 项可分。"
              f"有理凸包检查仍冲突的输入为 {', '.join(failed_hull) or '无'}。"
              "凸包检验针对压缩图上的这组位置样本，不排除改变图结构、引入析取或其他表达形式。", "",
              f"单关系纯整数先尝试位置搜索，{sum(samples.location(profile[h]['location'])=='conflict' for h in integer)} 项在该阶段库冲突。"
              "表中最终原因取之后的算术析取阶段。单守卫双界析取将所有原线性方向下的二元析取与单个布尔条件组合，"
              "其范围比最先尝试的少量有守卫一元方向更广。", "",
              "## 5. 从原程序重新求解", "",
              f"全部 {sum(len(v) for v in probes.values())} 次首轮诊断用独立进程，每项 10 秒、1 GiB，最多 {workers} 项并行。"
              "仅对匿名输入启用诊断条件，程序名、历史样本、外部模型均未传给求解器。"
              "首轮 ICE 和末段 BMC 的代码不变。诊断结果不回填正式成绩。", "",
              "| 诊断 | 适用范围 | 输入 | 获证 | 超时 | 其他未定 |",
              "|---|---|---:|---:|---:|---:|"]
    for m, rows in probes.items():
        group = ("全部差集" if m in run.MODES else "贪心受限" if m in ev.choices.MODES
                 else "位置候选冲突" if m=="local_or" else "未完成扩展选择")
        timeout = sum(r["status"]=="TIMEOUT" for r in rows.values())
        lines.append(line("["+LABELS[m]+"]("+m+".jsonl)", group, len(rows), len(wins(rows)), timeout,
                          len(rows)-timeout-len(wins(rows))))
    lines += ["", "- 时间对照将位置与析取阶段的局部上限分别调到剩余时间的 90% 且最多 7.5 秒，"
              "逆向候选阶段上限从 1.5 秒调到 2.75 秒。轮数对照将位置逆推、位置掩码和追加析取轮数上限乘三。"
              "联合对照同时调整。", "- 放宽子句数只改追加析取选择器，trim 还会在每次验证前反向删除冗余子句。"
              "位置内析取仅在原位置选择器返回空结果后启用，两个线性界必须来自同一位置。"
              "直接进入析取跳过原守卫续搜，保留其中的单列。", "",
              f"首轮诊断去重后获证 {len(wins_any)} 项。仅对这些输入的获证设置及默认设置做 {ev.TRIALS} 次配对复测，"
              f"最多 {repeats} 项并行，外部预算不变。下表为复测获证次数，空白表示没有复测。", "",
              line("程序", *(LABELS[k] for k in ev.MODES)), line("---", *(["---:"]*len(ev.MODES)))]
    contrast = set()
    for h in sorted(wins_any, key=lambda x:info[x]["input"]):
        def score(m):
            group = checks_for(checks,h,m)
            return sum(r["status"]=="PROVED" for r in group) if group else ""
        if score("profile")==0 and any(score(m)==ev.TRIALS for m in ev.MODES[1:]):
            contrast.add(h)
        lines.append(line("`"+info[h]["input"]+"`",*(score(m) for m in ev.MODES)))
    used = {h for h in wins(probes["local_or"]) if probes["local_or"][h]["max_pairs"]}
    lines += ["", f"其中 {len(contrast)} 项在默认设置下复测全部失败，至少一组诊断全部成功。"
              f"位置对照首轮获证中 {len(used)} 项实际选中过位置内析取。"
              "原流程在新分支前获证的输入不能归因于新分支。复测只选首轮成功项，不能外推出整个开发集的净增益。", "",
              "## 6. 外部模型核验与删除实验", "",
              f"沿用此前独立核验通过的导出模型，使用冻结 E 再次逐条检查 {sum(len(r['models']) for r in evidence.values())} 份模型。"
              "对每份模型按类别删除顶层合取项并复查原始规则。下表统计至少一份模型删除后失败的程序，"
              "同一程序可占多列。它衡量特定证书的依赖，不能据此断定所有证明都必须包含这类约束。", "",
              "| 结构 | 有模型 | 多位纯布尔 | 多布尔位与整数混合 | 多算术比较析取 | 单比较含至少三个整数变量 | 整数不等于 |",
              "|---|---:|---:|---:|---:|---:|---:|"]
    for label, group in cohorts:
        lines.append(line(label, sum(bool(evidence[h]["models"]) for h in group),
                          *(sum(needed(evidence[h], k) for h in group) for k in TAGS)))
    missing = sorted(info[h]["input"] for h in ids if not evidence[h]["models"])
    lines += ["", "缺少合格导出模型的程序仍计入按正式判定定义的差集。"
              f"本轮缺少模型的输入为 {', '.join(missing) or '无'}。", "",
              "## 7. 开发建议", "",
              "1. 优先评估按位置惰性生成的算术析取，保留原局部搜索，并在候选冲突后启动。特别检查图压缩后的证书还原。"
              "所有候选都要通过原始 Horn 规则验证。",
              "2. 在单关系上对比现有贪心选择与先放宽、再删冗余的选择方式。跟踪新反例触发的下一轮冲突。"
              "另行处理多布尔位守卫、阈值和同余关系，避免一次性展开全库。",
              "3. 仅对尚未收敛且存在可行候选的组研究追加预算。正式接入前应在全部开发输入上检查已证程序、错误检出和耗时。",
              "", "逐程序表中的 cause 对应最后一个证明阶段。fit 列只记录固定样本的可分性或子句数。"
              "外部模型字段中的 init、step、bad 是删除后第一个失败的验证条件，pass 为仍然通过。"
              "所有诊断均与正式版本隔离。", ""]
    return "\n".join(lines)


def generated(folder, replay=0):
    data = load(folder)
    rows = list(comparison(*data[:7]))
    if replay and ev.replay(data[4], data[5], replay) != data[6]:
        raise ValueError("witness replay changed")
    return {"comparison.csv": old.csv_text(tuple(rows[0]), rows), "RESULTS.md": render(*data)}


def manifest(folder):
    return "".join(f"{base.sha(folder/name)}  {name}\n" for name in (*RAW,"comparison.csv","RESULTS.md"))


def archive(folder, dest):
    if dest.exists() and any(dest.iterdir()):
        raise FileExistsError("choose an empty directory")
    files = generated(folder)
    dest.mkdir(exist_ok=True, parents=True)
    for name in RAW:
        shutil.copyfile(folder/name, dest/name)
    for name, text in files.items():
        (dest/name).write_text(text, encoding="utf-8")
    (dest/"SHA256SUMS").write_text(manifest(dest))


def audit(folder, workers=0):
    files = generated(folder, workers)
    if manifest(folder) != (folder/"SHA256SUMS").read_text() or any(
            (folder/name).read_text(encoding="utf-8") != text for name, text in files.items()):
        raise ValueError("incorrect stable gap archive")
    print("Verified paired development gap, witness records and derived tables")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", type=Path, default=run.ARCHIVE)
    parser.add_argument("--from-run", type=Path)
    parser.add_argument("--replay", action="store_true")
    parser.add_argument("--workers", type=int, default=8)
    args = parser.parse_args()
    if args.from_run:
        archive(args.from_run, args.archive)
    audit(args.archive, args.workers if args.replay else 0)
