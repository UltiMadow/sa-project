"""Common paired tables for successive phase synthesis methods."""

from collections import Counter

from loopinv.suites import dump
from . import reachability, scheduling_report as base


def paired_report(root, output, *, method, control, families, title, family_title, label,
                  check_control, check_method, kinds=None):
    config, pairs = base.audit(root, **{"compare_"+method: True})
    sources = {}
    families = ({c["name"]: c["family"] for c in reachability.load("aeval") if c["family"] in families}
                if config["suite"] == "dev" else {})
    attempts, proofs, errors, targets, others = [], [], [], [], []
    for pair in pairs:
        a, b = pair[control], pair[method]
        if a[method]:
            raise ValueError("unexpected candidate metadata for control")
        check_control(a)
        info = check_method(b)
        if info is not None:
            attempts.append(info)
            if info["proved"]:
                proofs.append(pair["case"])
                if kinds:
                    sources[pair["case"]] = info["partitions"][0]["kind"]
        for m in config["profiles"]:
            if pair[m]["status"] == "ERROR":
                errors.append(dict(case=pair["case"], method=m, reason=pair[m]["reason"]))
        (targets if pair["suite"] == "aeval" and a["case"] in families else others).append(pair)

    def metrics(group):
        return {m: base.metrics(group, m) for m in config["profiles"]} if group else {}

    stats = metrics(pairs)
    groups = {s: metrics([p for p in pairs if p["suite"] == s]) for s in dict.fromkeys(p["suite"] for p in pairs)}
    changes = base.differences(pairs, control, method)
    safe = sum(p["expected"] == "PROVED" for p in pairs)
    unsafe = len(pairs)-safe
    generated = sum(bool(p["clauses"]) for p in attempts)
    tried = sum(bool(p["sizes"]) for p in attempts)
    queries = sum(p["generation_queries"] for p in attempts)
    seconds = round(sum(p["elapsed_ms"] for p in attempts)/1000, 6)
    direct = [name for name in changes["PROVED"]["gained"] if name in proofs]
    output.mkdir(parents=True, exist_ok=True)
    extra = {method + "_proofs": proofs, method + "_gains": direct}
    if kinds:
        gains = Counter(sources[name] for name in direct)
        extra.update(proof_sources=sources, gained_by_source=dict(gains))
    dump(output/"audit.json", dict(safe=safe, unsafe=unsafe, stats=stats, groups=groups, errors=errors,
         differences=changes, generated=generated, tried=tried, **extra,
         generation_queries=queries, generation_selection_s=seconds, target_families=metrics(targets),
         outside_families=metrics(others)))
    suite = "开发集" if config["suite"] == "dev" else "回归集"
    lines = [f"# {title} · {suite}", "",
             "[逐例结果与证据](results.csv) · [配置与输入摘要](config.json) · [复核统计](audit.json)", "",
             f"共 {len(pairs)} 个输入，两组都使用固定预算交替调度。每例 10 秒，证明最多 2 秒、128 轮。"
             f"每次独立求解，轮换派发顺序，并发上限为 {config['workers']}。"
             "累计时间包含失败、在线核验和超时清理。所有证明和错误路径均已独立复核。", "",
             "| 方法 | 安全证明 | 错误检出 | 判定率 | 未定 | 异常 | 查询数 | 累计秒 | 中位毫秒 | P95 毫秒 |",
             "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|"]
    for m, x in stats.items():
        lines.append(f"| {m} | {x['proved']}/{safe} | {x['violated']}/{unsafe} | "
                     f"{(x['proved']+x['violated'])/len(pairs):.2%} | {x['unknown']} | {x['errors']} | "
                     f"{x['queries']} | {x['seconds']:.2f} | {x['median_ms']:.2f} | {x['p95_ms']:.2f} |")
    lines += ["", "## 分组结果", "", "判定列依次为安全证明数和错误检出数。", "",
              f"| 数据集 | {control} | {method} | {control} 秒 | {method} 秒 |", "|---|---:|---:|---:|---:|"]
    for s, group in groups.items():
        a, b = group[control], group[method]
        lines.append(f"| {base.TITLES[s]} | {a['proved']} / {a['violated']} | {b['proved']} / {b['violated']} "
                     f"| {a['seconds']:.2f} | {b['seconds']:.2f} |")
    lines += ["", "## 候选与配对差异", "",
              f"{generated} 个输入生成了{label}候选，{tried} 个提交验证，{len(proofs)} 个直接证明成功，"
              f"其中 {len(direct)} 个是新增证明。候选生成共 {queries} 次 SMT 查询，生成与筛选累计 {seconds:.3f} 秒。", ""]
    if kinds:
        counts = Counter(sources.values())
        lines += ["| 证明来源 | 直接证明 | 其中新增 |", "|---|---:|---:|"]
        lines.extend(f"| {name} | {counts[k]} | {gains[k]} |" for k, name in kinds.items())
        lines.append("")
    for status, delta in changes.items():
        for key, verb in (("gained", "新增"), ("lost", "丢失")):
            cases = delta[key]
            lines.append(f"- {status} {verb} {len(cases)} 个" + ("，" + "、".join(cases) if cases else "") + "。")
    if targets:
        lines += ["", f"## AE-VAL {family_title}", "", f"时间单位为毫秒，最后两列均为 {method} 的数据。", "",
                  f"| 输入 | 程序族 | {control} | {method} | 原耗时 | 新耗时 | 查询 | {label}直接证明 |",
                  "|---|---|---|---|---:|---:|---:|---|"]
        for pair in targets:
            a, b = pair[control], pair[method]
            mark = "是" if pair["case"] in proofs else "—"
            if kinds and pair["case"] in sources:
                mark = kinds[sources[pair["case"]]]
            lines.append(f"| {b['case']} | {families[b['case']]} | {a['status']} | {b['status']} | "
                         f"{a['elapsed_ms']} | {b['elapsed_ms']} | {b['queries']} | {mark} |")
    for error in errors:
        lines += ["", f"{error['case']} 的 {error['method']} 运行异常，{error['reason']}。"]
    (output/"RESULTS.md").write_text("\n".join(lines)+"\n", encoding="utf-8")
