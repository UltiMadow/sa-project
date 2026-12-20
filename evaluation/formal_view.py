"""Offline tables for the formal development comparison."""
import json
from pathlib import Path

from .formal_metrics import NAMES, ORDER, INTERNAL


def summary(scores, pairs, stability, intervals, total, disputes, errors):
    lines = [
        "# LoopInv 正式开发集实验",
        "",
        "[实验解读](NOTES.md) · [离线筛选](comparison.html) · [逐题数据](comparison.csv) · "
        "[分组统计](scores.csv) · [配对数据](paired.csv) · [增减清单](changes.csv)",
        "",
        "主版 context-steady 使用 m14.5-frozen。805 题、162 组、13 种方法，每项 10 秒，"
        "1 GiB，单逻辑 CPU。固定 8 槽，每题在同一槽轮换执行。所有方法只用首次运行计分。",
        "",
        f"参考安全含 483 个已验证和 45 个投票样本，参考错误 265 个。12 个弱参考另列，仍计入总体分母。"
        f"发现 {disputes} 个需要裁决的输入，保守列不计其答案。独立重放范围为主测和复测中 "
        f"{total:,} 份 LoopInv、增量 BMC 和 ICE-DT 证据。外部证据类型见 [evidence.csv](evidence.csv)。",
        "",
        "## 覆盖与资源",
        "",
        "| 方法 | 证明 /528 | 验证子集 /483 | 检错 /265 | 弱参考判定 /12 | 原生解决 | 保守解决 | 总体 | 组等权 | 超时 | 未定 | 不支持 | 异常 |",
        "| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |"]
    def match(r, key, metric):
        return f"{r[key]} ({r[metric]:.2f}%)" if r[metric]!="" else "—"
    for r in scores:
        lines.append(f"| {NAMES[r['method']]} | {match(r,'proved','proof_pct')} | {r['validated']} | "
                     f"{match(r,'violated','detection_pct')} | {r['weak_hits']} | {r['raw_solved']} | {r['solved']} | "
                     f"{r['rate']:.2f}% | {r['group_pct']:.2f}% | {r['timeouts']} | {r['unknown']} | "
                     f"{r['unsupported']} | {r['failures']} |")
    lines += ["","增量 BMC 只检错，ICE-DT 只证明，两者的全体解决率仅说明任务覆盖范围。"
              "总体与组等权使用保守结果。异常与争议细节见 [exceptions.csv](exceptions.csv)。","",
              "| 方法 | 累计墙钟 s | CPU s | 峰值 MiB | 1 秒内 | 全体中位 ms | 获证中位 ms | 检错中位 ms | PAR-2 s |",
              "| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |"]
    def fmt(x):
        return "—" if x=="" else f"{x:.2f}"
    for r in scores:
        lines.append(f"| {NAMES[r['method']]} | {r['wall_s']:.2f} | {r['cpu_s']:.2f} | {r['peak_mib']:.1f} | "
                     f"{r['fast']} | {r['median_ms']:.2f} | {fmt(r['proof_ms'])} | {fmt(r['error_ms'])} | {r['par2_s']:.3f} |")
    lines += ["","时间含启动、解析和预算内核验。累计时间为逐题相加，PAR-2 对未解决项计 20 秒。","",
              "## 相邻消融与主版配对","",
              "| 对照 → 候选 | 新增证明 | 丢失证明 | 新增检错 | 丢失检错 | 共同证明 | 共同检错 | 共同未决 | 共同解决墙钟差 s |",
              "| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |"]
    for r in pairs:
        if r["scope"]=="all":
            lines.append(f"| {NAMES[r['before']]} → {NAMES[r['after']]} | {r['gain_proof']} | {r['loss_proof']} | "
                         f"{r['gain_error']} | {r['loss_error']} | {r['proof']} | {r['error']} | "
                         f"{r['neither']} | {r['common_delta_s']:+.2f} |")
    lines += ["","差值为候选减对照。单向方法只解读其支持的方向。","",
              "## 配对程序族重抽样","",
              "| 主版减对照 | 样本 | 组数 | 差值（百分点） | 95% 区间 |","| --- | ---: | ---: | ---: | ---: |"]
    for r in intervals:
        lines.append(f"| {NAMES[r['method']]} | {r['n']} | {r['groups']} | {r['main_delta_pp']:+.2f} | "
                     f"[{r['low_pp']:+.2f}, {r['high_pp']:+.2f}] |")
    lines += ["","同一轮抽取相同程序族，重复 10,000 次，种子 145。ICE-DT 只看安全参考，"
              "其余看全体。区间描述程序族组成的敏感性，不能量化机器计时波动。","",
              "## 重复性","",
              "| 面板 | 方法 | 每轮题数 | 主测 | 复测一 | 复测二 | 三次全成 | 有波动 | 三次全败 |",
              "| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |"]
    for r in stability:
        if r["panel"] in ("fixed","previous","all"):
            lines.append(f"| {r['panel']} | {NAMES[r['method']]} | {r['n']} | {r['primary']} | {r['repeat1']} | "
                         f"{r['repeat2']} | {r['always']} | {r['sometimes']} | {r['never']} |")
    lines += ["","fixed 为固定 40 题，previous 为 43 题，all 额外包含八个内部配置首测判定有差异的题。"
              "后两次不覆盖主测。详见 [复测明细](retest.csv)。","",
              "## 证伪与残余问题","",
              "在 265 个参考错误上，LoopInv 与增量 BMC " +
              f"共同检出 {sum(x['main']==x['bmc']=='VIOLATED' for x in errors)} 项。"
              "检错用时和轨迹长度见 [cases.csv](cases.csv)，获胜阶段见 [phases.csv](phases.csv)。"
              "主版独有、其他工具独有和均未证明的安全参考见 [gap.csv](gap.csv)。",""]
    return "\n".join(lines)


def render(info,rounds,scores,disputes):
    items = []
    for h, block in sorted(rounds[0].items()):
        values = []
        for m in ORDER:
            r = block[m]
            seq = ([run[h][m]["status"] for run in rounds]
                   if h in rounds[1] and m in INTERNAL else None)
            values.append([r["status"],r["elapsed_ms"],r["reason"],seq,r.get("phase","")])
        items.append([info[h]["input"],info[h]["shape"],info[h]["label"],values,disputes.get(h,"")])
    data = dict(methods=ORDER, names=[NAMES[m] for m in ORDER],scores=scores,items=items)
    payload = json.dumps(data,ensure_ascii=False,separators=(",",":")).replace("<","\\u003c")
    return Path(__file__).with_suffix(".html").read_text().replace("__DATA__",payload)
