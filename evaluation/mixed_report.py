"""Generate per-case early-hull diagnostics from audited development artifacts."""
import argparse
from collections import Counter, defaultdict
import csv
import json
import re
from pathlib import Path

from . import hull_release as release, mixed_budget, mixed_domain
from .chc_deep_gap_report import ENGINES, write_csv
from .mixed_records import extended, index, records

TITLES = ("原域可证", "分区可解", "遗漏整数参数", "有限谓词不足", "扩阈值可解", "投影受限", "单区不足，路线待定")
SHORT = dict(zip(ENGINES, ("S", "GS", "GI", "GP", "GT", "E"), strict=True))
STOP = {"unsafe abstraction":"碰撞", "round limit":"轮次", "Boolean region limit":"区域", "proved":"成功"}


def classify(proof, fits, dense, strict, obstruction, projection, forced):
    """Order by constructive proof or checked necessity. No timeout inference."""
    if strict and not obstruction:
        raise ValueError("inconsistent strong obstruction")
    if obstruction and (fits or proof in ("fixed", "split", "all_bits")):
        raise ValueError("contradictory evidence")
    if proof == "fixed":
        if forced or projection:
            raise ValueError("contradictory fixed evidence")
        return 0
    if not forced and not obstruction:
        raise ValueError("inconclusive fixed probe")
    if fits or proof in ("split", "all_bits"):
        return 1
    if strict:
        return 2
    if obstruction:
        return 3
    if proof == "thresholds" or dense:
        return 4
    return 5 if projection else 6


def signature_example(path, slots):
    for a,b in zip(path[::2], path[1::2], strict=True):
        for k in slots:
            if a[k] != b[k]:
                return f"x{k}={a[k]}↔{b[k]}"
    return ""


def validate(folder, info):
    sha = release.stage.base.sha
    meta = json.loads((folder/"budget.json").read_text())
    cfg = json.loads((folder/"domain.json").read_text())
    if (meta["ids"] != list(info) or meta["limits"] != mixed_budget.ARMS
            or meta["runner"] != sha(Path(mixed_budget.__file__))
            or meta["timer"] != sha(Path(release.stage.run.__file__))
            or meta["memory"] != release.stage.base.LIMIT_AS
            or meta["package"] != release.SOURCE_SHA or cfg["source"] != release.SOURCE_SHA
            or meta["commit"] != release.RELEASE or cfg["commit"] != release.RELEASE
            or cfg["script"] != sha(Path(mixed_domain.__file__))
            or cfg["folder_sha"] != sha(folder/"budget.jsonl")
            or (cfg["limit_ms"], cfg["rounds"], cfg["regions"]) != (6000, 2048, 256)):
        raise ValueError("wrong frozen version or protocol")


def by_problem(folder, name):
    with (folder/(name+".csv")).open() as f:
        return list(csv.DictReader(f))


def summarize(folder):
    info, ext = mixed_budget.cohort()
    validate(folder, info)
    groups, links = extended(folder, info, ext)
    budgets = index(records(folder,"budget"), info, lambda batch:batch[0]["sha256"])
    ladder = index(records(folder,"ladder"), info)
    failures = index(by_problem(folder,"obstructions"), info)
    checked = index(by_problem(folder,"evidence"), info)
    expected = [(h,m) for h in info for m in ext[h]]
    def models(name):
        return index(by_problem(folder,name), expected, lambda r:(r["sha256"], r["engine"]))
    fits, forms = models("model_checks"), models("forms")
    repeats = defaultdict(list)
    for r in records(folder,"repeat"):
        if r["method"] != release.EARLY or r["sha256"] not in info:
            raise ValueError("wrong retest")
        repeats[r["sha256"]].append(r)
    rows = []
    for i,(h,data) in enumerate(info.items()):
        engines = ext[h]
        batch = budgets[h]
        if ([r["mode"] for r in batch] != list(mixed_budget.ARMS)[::(-1 if i%2 else 1)]
                or len({r["cpu"] for r in batch}) != 1 or any(
                    r["sha256"] != h or not 0 < r["elapsed_ms"] <= mixed_budget.ARMS[r["mode"]]
                    for r in batch)):
            raise ValueError("mismatched budget arms")
        normal, extra = sorted(batch, key=lambda r:r["mode"])
        ctx = next(e["stats"] for e in normal["events"] if e["event"]=="context")
        cases = groups[h]["stages"]
        chosen, source = mixed_domain.project(h, batch)
        if tuple(cases[0]["bits"]) != chosen or source != groups[h]["source"]:
            raise ValueError("wrong control projection")
        solved = [r for r in cases if r["stop"]=="proved"]
        proof = solved[0] if solved else {}
        arm = proof.get("mode","")
        tries = sorted(repeats[h], key=lambda t:t["repeat"])
        if tries and [t["repeat"] for t in tries] != [0,1,2]:
            raise ValueError("incomplete retests")
        wins = sum(t["status"]=="PROVED" for t in tries)
        w, link, l = failures[h], links[h], ladder[h]
        def hit(r):
            return r.get("stop") == "obstruction"
        full, proj, strict = link["full"], link.get("projection",{}), l.get("strict",{})
        if (int(checked[h]["proofs"]) != len(solved)+wins+sum(r["status"]=="PROVED" for r in batch)
                or int(checked[h]["paths"]) != hit(full)+hit(proj)
                or int(checked[h]["strict"]) != hit(strict)):
            raise ValueError("missing evidence replay")
        if any(fits[h,m]["check"] != "valid" for m in engines):
            raise ValueError("missing external verification")
        def match(k):
            return [m for m in engines if fits[h,m][k]=="fits"]
        def expanded(k):
            return [m["engine"] for m in l["models"] if m[k]=="fits"]
        if sorted(r["engine"] for r in l["models"]) != sorted([] if match("full") else engines):
            raise ValueError("missing model ladder")
        category = classify(arm, match("full"), expanded("thresholds"), hit(strict), hit(full),
                            hit(proj), w["fixed"]=="True")
        best = min((forms[h,m] for m in engines), default={},
                   key=lambda v:tuple(int(v[k]) for k in ("unparsed","kind","max_coeff","axes"))+(v["engine"],))
        fastest = min(engines, key=lambda m:float(data[m+"_elapsed_ms"]), default="")
        bound = next((label for k,label in [("convex","凸包"),("octagon","八边形"),("exact","任意差分"),
                                             ("full","全位单区"),("fixed","投影单区")] if w[k]=="True"),"—")
        blocks = strict if hit(strict) else full if hit(full) else proj
        witness = signature_example(blocks.get("path",[]), l["ints"][10:] if hit(strict)
                                    else l["ints"][:10] if hit(full) else l["controls"])
        note = []
        if tries:
            note.append(f"复测 {wins}/3")
        if arm:
            note.append({"fixed":"原域","split":"局部分区","thresholds":"扩阈值","all_bits":"全布尔"}[arm]
                        +f" {proof['rounds']} 轮/{proof['regions']} 区")
            if len(proof["proof"]) > 32000:
                note.append(f"证书 {len(proof['proof'])} 字符")
        if hit(blocks):
            note.append(("漏参" if hit(strict) else "同签名" if hit(full) else "投影")
                        +f"路径 {blocks['depth']} 步 {witness}")
        for title, names in (("原投影",match("projected")),("全位",match("full")),
                             ("扩阈值",expanded("thresholds")),("扩变量",expanded("axes"))):
            if names:
                note.append(f"{title}可表达 {len(names)} 份模型")
                break
        if not note:
            note.append(f"同签名路径查至 {full['through']} 步，未定")
        row = dict(sha256=h, input=data["input"], group=data["group"], label=data["label"],
                   program=Path(data["input"]).name.removesuffix("_000.smt2"),
                   class_id=category, diagnosis=TITLES[category], detail="，".join(note),
                   external_count=len(engines), external=" ".join(engines), fastest=fastest,
                   fastest_ms=data.get(fastest+"_elapsed_ms",""), bool_count=len(l["controls"]),
                   int_count=len(l["ints"]), selected_bits=" ".join(map(str,chosen)),
                   selected_ints=" ".join(map(str,l["ints"][:10])), cuts=" ".join(map(str,l["cuts"])),
                   original="TIMEOUT", replay=normal["status"], replay_ms=normal["elapsed_ms"],
                   extra=extra["status"], extra_ms=extra["elapsed_ms"], ctx_stop=ctx["stop"],
                   ctx_rounds=ctx["rounds"], ctx_regions=ctx["regions"],
                   initial_fixed=cases[0]["stop"], arm=arm, rounds=proof.get("rounds",""),
                   regions=proof.get("regions",""), splits=proof.get("cuts",""), ms=proof.get("ms",""),
                   length=len(proof["proof"]) if proof else "", retests=len(tries), wins=wins,
                   obstruction=bound, path_status=full["stop"], full_depth=full.get("depth",""),
                   through=full.get("through",""), strict_depth=strict.get("depth",""),
                   projected_depth=proj.get("depth",""), bridge=witness,
                   projected_fits=" ".join(match("projected")), full_fits=" ".join(match("full")),
                   axes_fits=" ".join(expanded("axes")), dense_fits=" ".join(expanded("thresholds")),
                   model_engine=best.get("engine",""), direction=best.get("example",""))
        rows.append(row)
    return sorted(rows,key=lambda r:(not r["external_count"],r["class_id"],r["program"]))


def markdown(rows):
    lines = ["# early-hull 布尔混合开发集逐题证据", "",
             "[判据和结论](NOTES.md) · [逐题原始字段](cases.csv) · [外部差集](focus.csv)", "",
             "S、GS、GI、GP、GT、E 依次对应 Spacer、Golem Spacer、IMC、PDKind、Split-TPA、Eldarica。"
             "外部耗时取历史单核成功者中的最短墙钟，单位为秒。不同题可能取到不同引擎。", "",
             "阻碍列给出样本排除的最强单区语言。路径列的步数只计真实转移，"
             "同签名跳转可连接不同状态。变量按关系参数从 0 编号。"
             "方向列取一份经核验的外部模型举例，省略常数与比较符，不能推出它是唯一解。", ""]
    for focus in (True, False):
        part = [r for r in rows if bool(r["external_count"]) == focus]
        header = "外部有证明" if focus else "六个单核引擎均未证明"
        lines.extend([f"## {header}的 {len(part)} 题", ""])
        columns = ["程序","主分类","复跑首轮上下文","单区阻碍","诊断证据"]
        if focus:
            columns += ["外部成功引擎","最快 / 秒","模型方向举例"]
        lines += ["| "+" | ".join(columns)+" |","|"+" --- |"*len(columns)]
        for r in part:
            cells = ["`"+r["program"]+"`",r["diagnosis"],STOP[r["ctx_stop"]],r["obstruction"],r["detail"]]
            if focus:
                cells += [" ".join(SHORT[m] for m in r["external"].split()),
                          f"{SHORT[r['fastest']]} {float(r['fastest_ms'])/1000:.3f}",
                          "`"+re.sub(r"(?<![0-9])1\*", "", r["direction"])+"`"]
            lines.append("| "+" | ".join(cells)+" |")
        lines.append("")
    return "\n".join(lines)


def run(folder, write):
    rows = summarize(folder)
    focus = [r for r in rows if r["external_count"]]
    write_csv(folder,"cases.csv",rows,write)
    write_csv(folder,"focus.csv",focus,write)
    counts = []
    for i,title in enumerate(TITLES):
        part = [r for r in rows if r["class_id"]==i]
        n = sum(bool(r["external_count"]) for r in part)
        counts.append(dict(diagnosis=title, total=len(part), external=n, rest=len(part)-n))
    write_csv(folder,"summary.csv",counts,write)
    page = folder/"CASES.md"
    content = markdown(rows)
    if write:
        page.write_text(content)
    if page.read_text()!=content:
        raise ValueError("stale case table")
    for c in counts:
        print(*c.values())
    for group in (rows,focus):
        print(len(group), Counter(r["obstruction"] for r in group), Counter(r["path_status"] for r in group))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("--write", action="store_true")
    args = parser.parse_args()
    run(args.folder, args.write)
