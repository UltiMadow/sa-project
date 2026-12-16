"""Prepare the official LIA-Lin inventory and deterministic, label-free family splits."""

from __future__ import annotations

import argparse
import csv
import json
import re
from collections import Counter, defaultdict
from pathlib import Path

from . import chc26_source as src
from .chc26_history import history_index, lookup
from .chc26_structure import summarize

OUTPUT = src.ROOT / "build/chc26/generated"
SPLITS = ("prior", "dev", "holdout")
SEED = "chc26-family-v1"
PARTITIONS = {
    "prior": "7122c75cb95f26c0f7768a7324610054dd30b6739d6dae9d6e2d156be956cd86",
    "dev": "14fab1c0d5a96446ca82b1f92a042faad11acffe19cc4c806d3a0333934bd76a",
    "holdout": "9824e800b3732891c8d812fd830e2188a4459a65f201729378b2c32b7a3a7bbb",
}
BASE = "c27b3f296ee2e2c5bfc9752b1b2d1b4c80145a0a"
NUMBERS = ("predicates", "relations", "max_arity", "rules", "init", "steps", "bad", "error_sink",
           "recursive", "bool_state", "bool_local", "locals", "ite", "div", "mod", "unresolved_updates",
           "history_checked")


def family(task):
    """Group known source variants; names never determine a verdict or a support tier."""
    origin, *dirs, file = task.lower().split("/")
    stem = re.sub(r"(_\d{3}){1,2}\.yml$", "", file)
    if origin.startswith("aeval-"):
        return "aeval/"+stem
    if "lustre" in dirs:
        # Keep all scales and edit chains of a protocol together.
        return "lustre/"+re.sub(r"\d+$", "", stem.lstrip("_").split("_")[0])
    if "llreve" in dirs or origin == "llreve-bench":
        name = re.sub(r"^(?:faulty|loop)__", "", stem).replace("!", "")
        return "llreve/"+re.split(r"\d|_merged|_safe|_unsafe|\.c", name)[0]
    if "reve" in dirs:
        return "reve/"+stem[:3]
    if "hola" in dirs:
        return "hola/"+stem.split(".")[0]
    if origin == "hcai-bench":
        stem = re.sub(r"^o[0-9]_", "", stem)
        stem = re.split("_(?:false|true)-", stem)[0]
    if origin == "rust-horn":
        stem = re.sub(r"-(?:safe|unsafe)$", "", stem)
    if stem.startswith("dillig"):
        return "dillig"
    if origin == "extra-small-lia" and stem.startswith("bouncy"):
        return "bouncy"
    if "ctigar" in dirs:
        stem = stem.removesuffix(".c").removesuffix("prime")
    stem = re.sub(r"([_-]?\d+|_m)+$", "", stem)
    return origin+"/"+stem


def prior(task, key, previous):
    if task.startswith(("aeval-unsafe/", "aeval-benchmarks/")):
        return "aeval-source"
    if previous:
        return "history:"+previous
    # Conservative provenance flags from LaM4Inv's b2-dev family ledger.
    if (key == "hola/20" or "/gj2007_" in task or "/hhk2008" in task or "-hhk2008" in task
            or re.search(r"/ctigar/(cars|ex1|fig2)\.c_", task)):
        return "possible-lam4inv"
    return ""


def scan(cache):
    index, history = history_index()
    rows = []
    for task, path, data in src.files(cache):
        try:
            stats, rules = summarize(data.decode())
        except Exception as exc:
            raise ValueError("could not inspect "+task) from exc
        matched, checked = lookup(rules, stats, index)
        rows.append(dict(task=task, input=path, source=task.split("/")[0], sha256=src.sha(data),
                         **stats, history_checked=int(checked), history_match=matched))
    return rows, history


def groups(rows):
    """Connected components over duplicate, provenance and syntax-template edges."""
    parent = {r["task"]: r["task"] for r in rows}

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    first = {}
    for r in rows:
        name = r["task"]
        r["family"] = family(name)
        r["exposure"] = prior(name, r["family"], r["history_match"])
        for k in ("family", "template", "normalized", "sha256"):
            other = first.setdefault((k, r[k]), name)
            left, right = sorted((find(name), find(other)))
            parent[right] = left
        r["duplicate_of"] = first["normalized", r["normalized"]]
        if r["duplicate_of"] == name:
            r["duplicate_of"] = ""
    result = defaultdict(list)
    for r in rows:
        r["group"] = src.sha(find(r["task"]).encode())[:16]
        result[r["group"]].append(r)
    return result


def holdout_groups(available):
    """Balance input and family counts with a 30% target. No labels or outcomes."""
    vectors, totals = {}, Counter()
    for key, rows in available.items():
        vector = Counter(groups=1)
        for r in rows:
            if not r["duplicate_of"]:
                vector.update(("total", r["source"], r["tier"]))
                vector.update(k for k in ("bool_state", "ite", "mod", "div") if r[k])
                if r["relations"] > 1:
                    vector["multi"] += 1
        vectors[key] = vector
        totals.update(vector)
    # Multiple deterministic starts avoid allocating just a few large families.
    # Integer arithmetic preserves tie-breaking on different Python versions.
    weights = {k: (4 if k in ("total", "groups") else 1)*(100000//v) for k, v in totals.items()}

    def cost(k, value):
        return (10*value-3*totals[k])**2 * weights[k]

    def trial(i):
        order = sorted(vectors, key=lambda k: src.sha(f"{SEED}/{i}/{k}".encode()))
        selected, current = set(), Counter()
        while True:
            changed = False
            for key in order:
                direction = -1 if key in selected else 1
                change = sum(cost(k, current[k]+direction*v)-cost(k, current[k])
                             for k, v in vectors[key].items())
                if change < 0:
                    selected.symmetric_difference_update({key})
                    current.update({k: direction*v for k, v in vectors[key].items()})
                    changed = True
            if not changed:
                return sum(cost(k, current[k]) for k in totals), i, selected

    return min(trial(i) for i in range(64))[2]


def partition(rows):
    clusters = groups(rows)
    available = {k: v for k, v in clusters.items() if not any(r["exposure"] for r in v)}
    held = holdout_groups(available)
    for key, cluster in clusters.items():
        split = "prior" if key not in available else "holdout" if key in held else "dev"
        for row in cluster:
            row["split"] = split


def validate(rows):
    manifest = "".join("./"+r["task"]+"\n" for r in rows).encode()
    src.tasks(manifest)
    for key in ("sha256", "normalized", "group", "family", "template"):
        by = {}
        for r in rows:
            if by.setdefault(r[key], r["split"]) != r["split"]:
                raise ValueError("cross-split "+key)
    unique = [r for r in rows if not r["duplicate_of"]]
    if (len({r["normalized"] for r in unique}) != len(unique)
            or any(r["exposure"] and r["split"] != "prior" for r in rows)
            or set(r["split"] for r in unique) != set(SPLITS)):
        raise ValueError("invalid split coverage")
    if any(src.sha(split_bytes(rows, s)) != PARTITIONS[s] for s in SPLITS):
        raise ValueError("partition differs from frozen family split")


def load_dev(archive=src.ARCHIVE, cache=src.CACHE):
    """Yield opaque IDs and development SMT-LIB only. No labels or test iteration API."""
    verify_archive(archive)
    rows = read_rows(archive)
    selected = {r["input"]: r for r in rows if r["split"] == "dev" and not r["duplicate_of"]}
    for path, data in src.read_inputs(cache, list(selected)):
        r = selected[path]
        if src.sha(data) != r["sha256"]:
            raise ValueError("input digest mismatch")
        yield r["sha256"], data


def stats(rows):
    return dict(inputs=len(rows), groups=len({r["group"] for r in rows}),
                tiers=dict(sorted(Counter(r["tier"] for r in rows).items())),
                reasons=dict(sorted(Counter(r["reason"] for r in rows).items())),
                sources=dict(sorted(Counter(r["source"] for r in rows).items())),
                features={k: sum(bool(r[k]) for r in rows) for k in
                          ("error_sink", "recursive", "bool_state", "bool_local", "locals", "ite",
                           "div", "mod", "unresolved_updates", "history_checked", "history_match")},
                multiple_relations=sum(r["relations"] > 1 for r in rows),
                multiple_init=sum(r["init"] > 1 for r in rows),
                multiple_steps=sum(r["steps"] > 1 for r in rows),
                multiple_bad=sum(r["bad"] > 1 for r in rows),
                max_arity=max(r["max_arity"] for r in rows), max_rules=max(r["rules"] for r in rows))


def read_rows(folder):
    with (folder / "inventory.csv").open(encoding="utf-8", newline="") as f:
        return [{**r, **{k: int(r[k]) for k in NUMBERS}} for r in csv.DictReader(f)]


def summarize_rows(rows, history):
    unique = [r for r in rows if not r["duplicate_of"]]
    by_split = {s: [r for r in unique if r["split"] == s] for s in SPLITS}
    return dict(revision=src.REVISION, source=src.URL, manifest_sha256=src.SHA256, solver_base=BASE,
                seed=SEED, holdout_target_percent=30, history=history,
                raw=stats(rows), exact_unique=len({r["sha256"] for r in rows}), unique=stats(unique),
                splits={s: stats(rs) for s, rs in by_split.items()},
                exposed=dict(sorted(Counter(r["exposure"] for r in unique if r["exposure"]).items())),
                duplicate_clusters=sum(n > 1 for n in Counter(r["normalized"] for r in rows).values()))


def table(rows):
    labels = sorted(set(r["source"] for r in rows))
    lines = ["| 来源 | 原始 | 字节去重后 | 规范化后 | 历史隔离 | 开发 | 最终留出 |",
             "| --- | ---: | ---: | ---: | ---: | ---: | ---: |"]
    for label in labels + ["合计"]:
        base = [r for r in rows if r["source"] == label or label == "合计"]
        unique = [r for r in base if not r["duplicate_of"]]
        counts = Counter(r["split"] for r in unique)
        cells = [len(base), len({r["sha256"] for r in base}), len(unique), *(counts[s] for s in SPLITS)]
        lines.append("| "+label+" | "+" | ".join(map(str, cells))+" |")
    return lines


def render(rows, info):
    raw, uniq, splits = info["raw"], info["unique"], info["splits"]
    dev, hold = splits["dev"], splits["holdout"]
    link = f"https://github.com/chc-comp/chc-comp26-benchmarks/blob/{src.REVISION}/LIA-Lin.set"
    lines = ["# CHC-COMP 2026 · LIA-Lin 静态分析与划分", "",
             f"[官方清单]({link}) · [逐项结构与重复映射](inventory.csv) · [统计与哈希](manifest.json) · "
             "[开发清单](dev.set) · [最终留出](holdout.set) · [历史隔离](prior.set)", "",
             f"固定官方提交 {src.REVISION}。本轮仅分析输入结构，未调用求解器判题。"
             "分组没有使用参考结论、竞赛成绩或运行时间。", "",
             "## 覆盖与去重", "", *table(rows), "",
             f"逐文件 SHA-256 发现 {raw['inputs']-info['exact_unique']} 个多余副本，规范化再合并 "
             f"{info['exact_unique']-uniq['inputs']} 项。{info['duplicate_clusters']} 个重复簇各保留清单中首次出现的任务。"
             "原清单的全部行仍可追溯，所有重复副本均随代表划分。", "",
             f"隔离的 {splits['prior']['inputs']} 项包括 108 项 AE-VAL、8 项疑似与 LaM4Inv 同源的输入和"
             " 1 项关联变体。疑似同源仅用于隔离，不当作语义重复删除。", "",
             f"非历史输入按程序族分配，目标留出 30%，实际 {hold['inputs']/(dev['inputs']+hold['inputs']):.2%}。"
             f"开发集有 {dev['groups']} 组，留出集有 {hold['groups']} 组。", "",
             "## 对现有单循环模型的适配程度", "",
             "冻结版没有通用 CHC 文件入口。以下数字衡量静态结构，不能解释为已导入成功或已解决的题数。"
             "历史 AE-VAL 的专用导入器针对上游版本，官方重写后的文件仍需核验。", "",
             "| 类别 | 原始 | 规范化后 | 历史隔离 | 开发 | 最终留出 |",
             "| --- | ---: | ---: | ---: | ---: | ---: |"]
    for k, label in (("A", "单关系整数仿射，结构直接匹配"), ("B", "需等式代入、分支拆分或精确算术适配"),
                     ("C", "需扩展或更强的预处理"), ("D", "无递归状态或非常规循环查询")):
        cells = [s["tiers"].get(k, 0) for s in (raw, uniq, *(splits[p] for p in SPLITS))]
        lines.append(f"| {k} · {label} | "+" | ".join(map(str, cells))+" |")
    lines += ["", "分类按顺序识别无递归状态、多关系、布尔状态、非常规查询、额外局部变量、未解析更新和扩展项。"
              "每项只计入一个主原因。下表的结构特征可以重叠。", "",
              "| 结构特征 | 原始 | 规范化后 | 开发 | 最终留出 |",
              "| --- | ---: | ---: | ---: | ---: |"]
    for k, label in (("multiple_relations", "多个有效关系"), ("multiple_init", "多个初始规则"),
                     ("multiple_steps", "多条转移规则"), ("multiple_bad", "多个错误前件"),
                     ("error_sink", "可折叠的零元错误谓词"), ("bool_state", "布尔状态参数"),
                     ("bool_local", "使用布尔局部变量"), ("locals", "存在额外局部变量"),
                     ("ite", "条件表达式 ite"), ("mod", "整数取模 mod"), ("div", "整数除法 div"),
                     ("unresolved_updates", "至少一条转移未识别出完整赋值"),
                     ("max_arity", "最大关系元数"), ("max_rules", "单例最多规则数")):
        values = [s[k] if k in s else s["features"][k] for s in (raw, uniq, dev, hold)]
        lines.append("| "+label+" | "+" | ".join(map(str, values))+" |")
    lines += ["", "## 主要适配障碍", "",
              "| 首个匹配原因 | 原始 | 规范化后 | 开发 | 最终留出 |",
              "| --- | ---: | ---: | ---: | ---: |"]
    for key, name in (("multiple_relations", "多关系"), ("boolean_state", "布尔状态"),
                      ("local_variables", "局部变量"), ("relational_updates", "一般关系式更新")):
        cells = [s["reasons"].get(key, 0) for s in (raw, uniq, dev, hold)]
        lines.append("| "+name+" | "+" | ".join(map(str, cells))+" |")
    lines += ["", "上表按 C 类的首个障碍互斥计数。同一程序仍可能需要多项扩展。"
              "其中有些布尔变量用于编码控制流，简单替换为 0/1 不能恢复所有转移的显式赋值。", "",
              "## 静态判据与局限", "",
              "- 只读 YAML 的输入文件字段。解析 SMT-LIB 语法树，展开 let 共享项，仅折叠唯一用途为推出 false 的零元错误谓词。"
              "按实际出现的关系和变量计数，忽略未使用的量词哑变量。",
              "- 规范化保留关系签名、参数顺序、整数常量、转移与错误条件。按状态参数位置重命名变量，"
              "对规则、合取和可交换运算排序。此过程只识别可证实的语法重复，不判定任意语义等价。",
              "- 仅分组时，额外使用同源文件族与忽略数值和错误条件的规则模板，将关联项按传递闭包绑定。"
              "按样本数、组数、来源、支持分级与布尔状态、多关系、ite、mod、div 的目标偏差分组，固定哈希顺序运行 64 次确定性分配。不同性质与参数仍各自计数。",
              f"- 历史结构索引扫描 {info['history']['total']} 条项目输入记录（含改写、重复与规模实验），"
              f"其中 {info['history']['outside_affine']} 条超出仿射比较范围。"
              f"本次可直接做历史仿射比对的有 {raw['features']['history_checked']} 项，"
              f"命中 {raw['features']['history_match']} 项。最多五维枚举坐标置换，更高维只按原顺序比较。"
              "另将 AE-VAL、疑似 LaM4Inv 同源任务及同组变体隔离。未命中不保证从未见过语义相同的程序。",
              "- 赋值识别迭代解析无环等式依赖。未识别完整赋值可能来自关系式编码、布尔约束或非确定性。"
              "C、D 类也保留在分母。最终评测需在原始规则上检查模型或反例。", ""]
    return "\n".join(lines)


def split_bytes(rows, split):
    return "".join("./"+r["task"]+"\n" for r in rows
                   if r["split"] == split and not r["duplicate_of"]).encode()


def report_files(rows, history, csv_data):
    info = summarize_rows(rows, history)
    result = {s+".set": split_bytes(rows, s) for s in SPLITS}
    result["inventory.csv"] = csv_data
    result["RESULTS.md"] = render(rows, info).encode()
    info["files"] = {k: src.sha(v) for k, v in result.items()}
    result["manifest.json"] = (json.dumps(info, ensure_ascii=False, indent=2)+"\n").encode()
    return result


def verify_archive(folder):
    data = json.loads((folder/"manifest.json").read_bytes())
    rows = read_rows(folder)
    validate(rows)
    old = [dict(r) for r in rows]
    partition(rows)
    if old != rows:
        raise ValueError("changed duplicate, exposure or partition mapping")
    expected = report_files(rows, data["history"], (folder/"inventory.csv").read_bytes())
    for name, content in expected.items():
        if (folder/name).read_bytes() != content:
            raise ValueError("archive mismatch: "+name)
    return data


def generate(cache, output):
    import io
    rows, history = scan(cache)
    partition(rows)
    validate(rows)
    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=list(rows[0]), lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)
    output.mkdir(parents=True, exist_ok=True)
    for name, content in report_files(rows, history, buf.getvalue().encode()).items():
        (output/name).write_bytes(content)
    return verify_archive(output)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cache", type=Path, default=src.CACHE)
    parser.add_argument("--output-dir", type=Path, default=OUTPUT)
    parser.add_argument("--audit", type=Path)
    args = parser.parse_args()
    info = verify_archive(args.audit) if args.audit else generate(args.cache, args.output_dir)
    print({s: v["inputs"] for s, v in info["splits"].items()})
