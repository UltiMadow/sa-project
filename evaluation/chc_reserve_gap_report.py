"""Derive and audit per-input evidence for the fixed 60 development misses."""

from __future__ import annotations

import argparse
import json
import shutil
from collections import Counter, defaultdict
from pathlib import Path
from statistics import median

from . import chc_report as old, chc_reserve as ref, chc_reserve_gap as run
from . import chc_reserve_evidence as ev, chc_residual_models as models
from .chc_layers_report import line, solved
from .chc_reserve import E
from .chc_baseline import sha

RAW = (*(m+".jsonl" for m in ev.MODES),"rechecks.jsonl","evidence.json","certificates.json")
FILES = (*RAW,"comparison.csv","RESULTS.md")
SHAPES = dict(mixed="单关系布尔混合",multi="多关系",integer="单关系纯整数")
CAUSES = dict(time="阶段超时",stop="掩码提前停止",conflict="候选冲突",choice="选择失败",
              cert="证书失败",cache="缓存上限",rounds="轮数上限",proved="诊断获证")
LABELS = dict(profile="默认诊断",time="放宽阶段时间",rounds="放宽轮数",both="同时放宽",
              direct="直接进入析取",octagon="增加八边形方向",mask_first="跳过反向搜索",
              uncompressed="跳过图压缩")
FIT = ("base","points","cuts","mod","triples","three_bits","guarded_or","or3","convex")
EXTERNAL = ("spacer","golem","ice-dt")


def classify(r):
    """Classify the last attempted proof stage. Earlier failures may co-exist."""
    if r["status"]=="PROVED":
        return "proved"
    stage = r.get("pair") or r.get("location") or {}
    stop = stage.get("stop","")
    if stage.get("rejected") and stage.get("arithmetic"):
        return "choice" if stage["viable"] else "conflict"
    if "cache limit" in stop:
        return "cache"
    if stop in ("no hypothesis","no hypothesis or round limit"):
        if "pair" in r or stage["mask_rounds"] >= 384:
            return "rounds"
        return "stop"
    if stop and stop in stage.get("certificate_errors",[]):
        return "cert"
    if "time" in stop or "unknown" in stop:
        return "time"
    raise ValueError("inspect unclassified stop "+stop)


def repeats(rows):
    by_key = defaultdict(list)
    for r in rows:
        by_key[r["mode"],r["sha256"]].append(r)
    return {k:sum(v["status"]=="PROVED" for v in group) for k,group in by_key.items()}


def certificates(folder,info,gap,workers):
    from . import chc_reserve_certificates as cert
    raw = json.loads((folder/"certificates.json").read_text())
    cfg = raw["config"]
    if cfg != cert.metadata(cfg["workers"]):
        raise ValueError("changed certificate probe")
    ids = {h for h in gap if info[h]["shape"]=="multi"}
    if [r["sha256"] for r in raw["rows"]]!=sorted(ids):
        raise ValueError("wrong multi-relation cohort")
    if workers:
        inputs = ev.native.inputs_for(dict.fromkeys(ids))
        with ev.pinned.package(commit=run.COMMIT,source_sha256=run.SOURCE) as pkg:
            if cert.verify(pkg,inputs,raw["rows"],workers)!=raw["checks"]:
                raise ValueError("raw formula replay mismatch")
    mapped = {}
    for row in raw["rows"]:
        h = row["sha256"]
        results = raw["checks"].get(h,[])
        if len(results)!=len(row["failures"]):
            raise ValueError("unchecked candidate")
        for check,failure in zip(results,row["failures"],strict=True):
            if check not in ("valid","partial","unknown","init","step","bad") or (
                    (check=="partial")!= (not failure["terms"])):
                raise ValueError("invalid direct replay")
        mapped[h] = dict(row,checks=results)
    return mapped


def load(folder,workers=0):
    gap,info,data,table = run.cohort()
    parent = ref.ARCHIVE/"repeat"
    if "".join(f"{sha(parent/f)}  {f}\n" for f in
               ("settings.json","runs.csv","comparison.csv","RESULTS.md")) != (parent/"SHA256SUMS").read_text():
        raise ValueError("independent repeat archive changed")
    again = ref.prior.check_rows(info,E,old.read_table(parent/"runs.csv",ref.bench.FIELDS))
    parallelism,probes = ev.read(folder,gap)
    meta,*checks = map(json.loads,(folder/"rechecks.jsonl").read_text().splitlines())
    ev.check_schedule(probes,meta,checks)
    evidence = json.loads((folder/"evidence.json").read_text())
    if set(evidence)!=set(gap):
        raise ValueError("incomplete evidence")
    exports = models.checked_exports(gap)
    counts = Counter(r["sha256"] for r in checks if r["status"]=="PROVED")
    for records in probes.values():
        counts.update(h for h,r in records.items() if r["status"]=="PROVED")
    for h,r in evidence.items():
        if r["certificates"]!=counts[h] or r["models"].keys()!=exports[h].keys():
            raise ValueError("unpaired certificate or model")
        profile = probes["profile"][h]
        if classify(profile)=="conflict" and r["fit"].get("base") is not False:
            raise ValueError("missing sample conflict")
        if any(v not in ("init","step","bad","pass","unknown") for e in r["models"].values() for v in e.values()):
            raise ValueError("invalid deletion check")
    if workers and ev.replay(probes,checks,workers)!=evidence:
        raise ValueError("replay mismatch")
    return gap,info,data,table,again,probes,checks,evidence,parallelism,meta["workers"],certificates(folder,info,gap,workers)


def comparison(inputs):
    gap,info,data,table,again,probes,checks,evidence,*_ = inputs
    wins = repeats(checks)
    for h in sorted(gap,key=lambda h:(info[h]["shape"],info[h]["input"])):
        row = {k:info[h][k] for k in ("sha256","input","shape","family","group")}
        r = probes["profile"][h]
        p,l = r.get("pair",{}),r.get("location",{})
        c = p.get("contexts",{})
        t = r.get("timings",{})
        ice = r["attempts"][0]
        row.update(owner=gap[h],primary=data[E][h]["status"],primary_ms=data[E][h]["elapsed_ms"],
                   independent=again[h]["status"],cause=classify(r),import_ms=r["import_ms"],
                   relations=r["shape"]["relations"],bits=r["shape"]["bits"],slots=r["shape"]["slots"],
                   first_exit=ice["reason"],first_rounds=ice["rounds"],first_samples=ice["samples"],
                   first_ms=ice["elapsed_ms"],first_select_ms=ice["selection_ms"],
                   attempts=len(r["attempts"]),fallback_ms=r.get("fallback_ms",""),
                   cert_errors=" | ".join(l.get("certificate_errors",[])))
        for name,stats,keys in (("loc",l,"stop elapsed_ms cutpoints backward_rounds backward_stop mask_rounds mask_columns local_rounds rejected viable extra_rounds grant_ms"),
                                ("pair",p,"stop elapsed_ms added expanded_rounds rows_scanned arithmetic rejected viable"),
                                ("ctx",c,"stop elapsed_ms rounds regions extra_rounds grant_ms fallback_ms")):
            for k in keys.split():
                row[name+"_"+k] = stats.get(k,"")
        for k in ("compress","backward","local_select","local_or","cert","guard","separate"):
            row[k+"_ms"] = t.get(k,"")
        for m in EXTERNAL:
            row[m] = table[h][m]["status"]
            row[m+"_ms"] = table[h][m]["elapsed_ms"]
        for m in ("spacer","golem"):
            tags = evidence[h]["models"].get(m)
            row[m+"_checked"] = int(tags is not None)
            for k in models.TAGS:
                row[m+"_"+k] = (tags or {}).get(k,"")
        for k in FIT:
            row["fit_"+k] = evidence[h]["fit"].get(k,"")
        for m,records in probes.items():
            result = records.get(h,{})
            row[m] = result.get("status","")
            row[m+"_reason"] = result.get("reason","")
            row[m+"_repeats"] = wins.get((m,h),"")
        aux = inputs[-1].get(h,{})
        row.update(aux_checkpoint=aux.get("checkpoint",""),aux_mask_rounds=aux.get("mask_rounds",""),
                   aux_mask_left_ms=aux.get("mask_left_ms",""),
                   aux_certificate_errors=" / ".join(x["reason"] for x in aux.get("failures",[])),
                   aux_failed_ops=" / ".join(x["op"] or "—" for x in aux.get("failures",[])),
                   aux_replay=" / ".join(aux.get("checks",[])))
        yield row


def mid(rows,key):
    values = [float(r[key]) for r in rows if r[key]!=""]
    return round(median(values),1) if values else "—"


def table(out,*titles):
    out.extend(["",line(*titles),line("---",*(["---:"]*(len(titles)-1)))])


def dependent(entry,tag):
    return any(x.get(tag) in ("init","step","bad") for x in entry["models"].values())


def render(inputs,rows):
    gap,info,data,external,again,probes,checks,evidence,workers,extra,_ = inputs
    main = data[E]
    groups = {k:[r for r in rows if r["shape"]==k] for k in SHAPES}
    names = {**SHAPES,"all":"合计"}
    groups["all"] = rows
    out = ["# CHC-COMP 2026 LIA-Lin 开发集 · 60 项未获证明的原因","",
           "[逐程序诊断](comparison.csv) · [默认轨迹](profile.jsonl) · [配对复测](rechecks.jsonl) · "
           "[离线证据](evidence.json) · [正式主测](../reserve/RESULTS.md)","",
           f"冻结 `reserved-or`（`{run.COMMIT[:7]}`）。从 805 个开发集程序按 SHA-256 取 Spacer 或 Golem 获证、"
           f"E 主测未获证的 {len(gap)} 项，分属 {len(set(r['group'] for r in rows))} 个划分组。"
           "外部基线沿用归档数据。Golem 使用 Spacer 引擎，两者有算法重叠。未运行最终留出集。",
           "","## 1. 正式差集"]
    table(out,"对照","对照获证","共同获证","仅对照获证","仅 E 获证")
    proved = solved(main,"PROVED")
    for name,methods in (("Spacer",["spacer"]),("Golem",["golem"]),("并集",["spacer","golem"])):
        ids = {h for h,v in external.items() if any(v[m]["status"]=="PROVED" for m in methods)}
        out.append(line(name,len(ids),len(ids&proved),len(ids-proved),len(proved-ids)))
    table(out,"结构","两者都证明","仅 Spacer","仅 Golem","合计","E 超时","ICE-DT 证明")
    for k,items in groups.items():
        counts = Counter(r["owner"] for r in items)
        out.append(line(names[k],*(counts[s] for s in ("spacer+golem","spacer","golem")),len(items),
                        sum(r["primary"]=="TIMEOUT" for r in items),sum(r["ice-dt"]=="PROVED" for r in items)))
    second = ev.native.select_gap(again,external)
    for title,ids in (("从差集移出",gap.keys()-second.keys()),("新进入差集",second.keys()-gap.keys())):
        out += ["","E 独立整轮复跑"+title+"的程序有 "+( "、".join("`"+info[h]["input"]+"`" for h in sorted(ids)) or "0 项")+"。"]
    out += ["",f"复跑的独立差集为 {len(second)} 项。以下全部分析固定使用主测的 60 项，不按复跑结果重新筛选。",
            "","## 2. 默认诊断的最后一个证明阶段","",
            f"独立进程、每项墙钟 10 秒、1 GiB、{workers} 个并发槽。采集探针会增加少量开销。"
            "单关系取最后的析取阶段，多关系取位置阶段。每例只计最后一次停止，早先的失败单独记录。"]
    table(out,"结构",*CAUSES.values())
    for k,items in groups.items():
        c = Counter(r["cause"] for r in items)
        out.append(line(names[k],*(c[tag] for tag in CAUSES)))
    out += ["","掩码提前停止表示在 384 轮之前结束且最后一次析取选择没有拒绝样本。"
            "它包含剩余时间保护和进度判断，日志不能进一步区分。选择失败表示闭包可分但贪心构造未完成。"
            "候选冲突只涉及固定样本和最后使用的有限候选库。证书失败按最后一次证书异常统计，包括核验时限。"]
    table(out,"结构","导入 ms","首轮 ICE ms","位置阶段 ms","析取阶段 ms","进入末段 BMC","末段 ms")
    for k,items in groups.items():
        out.append(line(names[k],*(mid(items,s) for s in ("import_ms","first_ms","loc_elapsed_ms","pair_elapsed_ms")),
                        sum(r["fallback_ms"]!="" for r in items),mid(items,"fallback_ms")))
    out += ["","时间是各自非空记录的中位数。末段从进入 BMC 计到进程结束。"
            "在这批外部已获证输入上，末段错误路径搜索无法提供安全证明。未知输入上的检错收益需要另行评测。"]
    table(out,"第一次 ICE 退出原因","项数")
    out.extend(line(reason,n) for reason,n in Counter(r["first_exit"] for r in rows).most_common())
    out += ["","## 3. 单关系的布尔分组与析取搜索"]
    table(out,"布尔分组退出原因","项数","轮数中位数","时间中位数 ms","后续未完成一次扩展选择")
    for reason in sorted({r["ctx_stop"] for r in groups["mixed"]}):
        items = [r for r in groups["mixed"] if r["ctx_stop"]==reason]
        out.append(line(reason or "未进入",len(items),mid(items,"ctx_rounds"),mid(items,"ctx_elapsed_ms"),
                        sum(r["pair_expanded_rounds"]==0 and r["profile"]!="PROVED" for r in items)))
    out += ["","unsafe abstraction 表示当前分组抽象包含违反性质的点，该点可能不可达。"
            "round limit 也可能来自进度保护提前停止。达到 384 轮的分组有 "
            +str(sum(r["ctx_rounds"]==384 for r in groups["mixed"]))+" 项。"]
    table(out,"结构","析取阶段超时","超时且扩展选择零轮","超时且做过扩展选择","有限库冲突")
    for k in ("mixed","integer"):
        items = groups[k]
        timeouts = [r for r in items if r["cause"]=="time"]
        zero = sum(r["pair_expanded_rounds"]==0 for r in timeouts)
        out.append(line(names[k],len(timeouts),zero,len(timeouts)-zero,sum(r["cause"]=="conflict" for r in items)))
    out += ["","## 4. 多关系的证书与位置搜索","",
            "下表包含反向搜索和位置搜索出现过的全部证书异常。反向搜索失败后仍可进入位置掩码学习，"
            "故此处的程序数可大于最终停止在证书阶段的程序数。"]
    table(out,"输入","异常记录","最后停止类型")
    for r in groups["multi"]:
        if r["cert_errors"]:
            out.append(line("`"+r["input"]+"`",r["cert_errors"].replace(" | ","，"),CAUSES[r["cause"]]))
    out += ["","### 补充检查 · 序列化失败的候选能否直接满足原规则","",
            "独立重跑 23 个多关系输入，保留异常时已恢复全部位置的 Z3 表达式。"
            "按原布局代入每条 Horn 规则，重新检查初始化、归纳保持和错误排除。"
            "离线验证单份候选最多 30 秒，未恢复全部位置的候选记作 partial。"
            "valid 只表示离线通过，不计为限时获证。两次运行到达的阶段可能不同。"
            "见[候选原文与检查记录](certificates.json)。"]
    table(out,"程序","异常","失败运算符","原规则核验")
    for r in groups["multi"]:
        if r["aux_replay"]:
            out.append(line("`"+r["input"]+"`",r["aux_certificate_errors"],r["aux_failed_ops"],r["aux_replay"]))
    kept = [r for r in groups["multi"] if "valid" in r["aux_replay"]]
    out += ["",f"共有 {len(kept)} 个程序至少得到一份有效的完整候选。"
            "运算符取转换器抛错时最内层的 SMT 子项，— 表示异常发生在其他步骤。"]
    out += ["","## 5. 隔离对照","",
            "所有诊断仍受 10 秒外部时限约束。时间对照将位置阶段初始预算上限从 4 秒调至 7.5 秒，反向搜索从 1.5 秒调至 2.75 秒，"
            "析取阶段初始预算上限从 5.5 秒调至 7.5 秒，两者初始切片最多使用剩余时间的 90%。分组初始上限从 1.35 秒调至 2.7 秒，比例从 36% 调至 60%。"
            "轮数对照将位置传播、掩码、分组、析取的局部轮数参数乘三，保留原进度判断。",
            "","直接进入析取只跳过原守卫续搜。八边形对照给分组增加整数和及其相反数，沿用原变量与阈值。"
            "跳过反向搜索仍做图压缩。跳过压缩仍做反向搜索。未进入改动位置的成功单独列出。"]
    table(out,"配置","程序数","获证","超时","其他","获证但未进入改动位置")
    for m,records in probes.items():
        c = Counter(v["status"] for v in records.values())
        pre = sum(r["status"]=="PROVED" and not r.get("calls") for r in records.values()) if m in ev.routes.MODES else "—"
        out.append(line(LABELS[m],len(records),c["PROVED"],c["TIMEOUT"],len(records)-c["PROVED"]-c["TIMEOUT"],pre))
    wins = repeats(checks)
    ids = {h for _,h in wins}
    out += ["",f"首轮共 {sum(map(len,probes.values()))} 次运行，获证去重后 {len(ids)} 项。"
            f"对首轮获证设置和同一输入的默认设置做 {ev.TRIALS} 轮配对复测，最多 {extra} 项并发，共 {len(checks)} 次。"
            "下表列出复测成功次数，空白表示没有安排复测。结果不计入 E 的正式成绩。"]
    table(out,"输入",*LABELS.values())
    for h in sorted(ids,key=lambda h:info[h]["input"]):
        out.append(line("`"+Path(info[h]["input"]).name+"`",*(wins.get((m,h),"") for m in LABELS)))
    out += ["","## 6. 用反例重建候选冲突","",
            "从正例开始，若现有列均无法排除某条蕴含的前件，就强制接纳后件，反复闭包并检查负例。"
            "多关系按位置独立建列，保留跨位置蕴含和位置内双界析取。1 表示能拟合当前样本，0 表示不能，空白表示未试。"
            "扩展分别加入原库，拟合成功仍须通过原程序的归纳检查。"]
    table(out,"输入","状态数","原库","阈值","小模数","三元线性","三布尔位","布尔守卫算术析取","三算术界析取","位置内凸包")
    for r in rows:
        if r["fit_base"]!="":
            out.append(line("`"+r["input"]+"`",r["fit_points"],*(int(r["fit_"+k]) if r["fit_"+k]!="" else ""
                             for k in ("base",*FIT[2:]))))
    out += ["","## 7. 外部模型核验与删除实验","",
            f"在冻结 E 上重放 {sum(r['certificates'] for r in evidence.values())} 份诊断证明和 "
            f"{sum(len(r['models']) for r in evidence.values())} 份外部模型。对已核验的外部模型按类别删除顶层合取项。"
            "每列按至少一个模型删除后失败的程序数统计，可重叠。依赖只对给定证书成立。"]
    table(out,"结构","有模型","多位纯布尔","多布尔位与整数","多算术比较析取","单比较至少三个整数变量","整数不相等（≠）")
    for k,items in groups.items():
        entries = [evidence[r["sha256"]] for r in items]
        out.append(line(names[k],sum(bool(e["models"]) for e in entries),
                        *(sum(dependent(e,tag) for e in entries) for tag in models.TAGS)))
    missing = [info[h]["input"] for h,r in evidence.items() if not r["models"]]
    if missing:
        out += ["","没有可复核导出模型的程序仍保留在判定差集中，分别为 "+"、".join(missing)+"。"]
    out += ["","## 8. 程序族分布"]
    table(out,"结构及程序族","数量",*CAUSES.values())
    for k in SHAPES:
        for family,n in Counter(r["family"] for r in groups[k]).most_common():
            c = Counter(r["cause"] for r in groups[k] if r["family"]==family)
            out.append(line(names[k]+" · "+family,n,*(c[tag] for tag in CAUSES)))
    return "\n".join(out)+"\n"


def archive(folder, source=None, workers=0):
    root = source or folder
    inputs = load(root,workers)
    rows = list(comparison(inputs))
    files = {"comparison.csv":old.csv_text(tuple(rows[0]),rows),"RESULTS.md":render(inputs,rows)}
    if source:
        if folder.exists() and any(folder.iterdir()):
            raise FileExistsError("choose an empty archive")
        folder.mkdir(parents=True,exist_ok=True)
        for name in RAW:
            shutil.copyfile(source/name,folder/name)
        for name,text in files.items():
            (folder/name).write_text(text,encoding="utf-8")
    checks = "".join(f"{sha(folder/p)}  {p}\n" for p in FILES)
    if source:
        (folder/"SHA256SUMS").write_text(checks)
    if checks != (folder/"SHA256SUMS").read_text() or any(
            (folder/name).read_text(encoding="utf-8") != value for name,value in files.items()):
        raise ValueError("diagnostic archive changed")
    print("Verified",len(rows),"development inputs and",len(inputs[6]),"paired repeats")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive",type=Path,default=run.ARCHIVE)
    parser.add_argument("--from-run",type=Path)
    parser.add_argument("--workers",type=int,default=8)
    parser.add_argument("--replay",action="store_true")
    args = parser.parse_args()
    if args.workers<1:
        parser.error("invalid worker count")
    archive(args.archive,args.from_run,args.workers if args.replay else 0)
