"""Human-readable names for experiments. Archived keys remain stable for replay."""

from __future__ import annotations

import csv
import json
from collections import Counter

from loopinv import m41, suites

DATASETS = {
    "core": "Code2Inv-Core",
    "extended-dev": "Code2Inv-Extended-Dev",
    "challenge": "Synthetic-Challenge",
    "b2-dev": "LaM4Inv-Linear-Dev",
    "extended-test": "Code2Inv-Extended-Test",
    "holdout": "Code2Inv-Holdout",
    "modular": "Synthetic-Modular",
    "scale": "Scalability",
}
METHODS = {
    "M6.3": "LoopInv",
    "spacer": "Z3 Spacer",
    "golem": "Golem",
    "ice-dt": "ICE-DT",
    "M4.3": "LoopInv (Adaptive Search)",
    "Q": "LoopInv (Postcondition)",
    "both-fresh": "LoopInv (Property Guidance)",
    "M4.4": "LoopInv (Feedback Reuse)",
    "parity": "LoopInv (Parity)",
    "gcd": "LoopInv (Global Congruences)",
    "gcd-phase": "LoopInv (Conditional Congruences)",
    "M6.1": "LoopInv (Conserved Equalities)",
    "M6.2": "LoopInv (Branch Bounds)",
    "M6": "LoopInv (Affine Relations)",
}
# Each group is a paired trial. Do not mix measurements across archive dates.
TRIALS = (
    ("性质引导与反馈复用", "m44", "M4.3"),
    ("固定模数与自动发现", "m5", "both-fresh"),
    ("全局与条件同余", "m5/phase", "gcd"),
    ("守恒方向与分支辅助界", "m6", "gcd-phase"),
    ("分支条件等式", "m63", "M6"),
)


def ablations():
    """Reformat the audited development archives, without drawing new test samples."""
    lines = ["# LoopInv 开发集消融对照", "",
             "每节使用同一轮 828 个输入的配对结果。新增和丢失均相对该节指定的对照。"
             "不同节的运行时间和个别超时可能变化，请在同一节内比较。"
             "下表复用历史记录，两个泛化评测子集均未用于消融。", ""]
    manifest = {s: m41.digest(p) for s, p in m41.MANIFESTS.items()}
    seen = {}
    for title, archive, control in TRIALS:
        root = suites.ROOT.parent / archive / "dev"
        config = json.loads((root / "config.json").read_text(encoding="utf-8"))
        audit = json.loads((root / "audit.json").read_text(encoding="utf-8"))
        table = root / "results.csv"
        if (config["csv_sha256"] != m41.digest(table) or config["csv_sha256"] != audit["csv_sha256"]
                or config["manifests"] != manifest or config["timeout_ms"] != 10000):
            raise ValueError(f"archive mismatch in {archive}")
        groups = {name: {} for name in config["profiles"]}
        with table.open(encoding="utf-8", newline="") as file:
            for row in csv.DictReader(file):
                key = row["split"], row["case"], row["coefficient"]
                group = groups[row["profile"]]
                if key in group:
                    raise ValueError("duplicate development measurement")
                group[key] = row
        if len(groups[control]) != 828 or any(g.keys() != groups[control].keys() for g in groups.values()):
            raise ValueError("unpaired development measurements")
        coverage = Counter(k[0] for k in groups[control])
        if not seen:
            lines += ["纳入 " + "、".join(f"{DATASETS[s]}（{n}）" for s, n in coverage.items()) + "。", ""]
        proofs = {p: {k for k, r in g.items() if r["status"] == "PROVED"} for p, g in groups.items()}
        base = proofs[control]
        lines += [f"## {title}", "", f"以 {METHODS[control]} 为对照。[对应原始记录](../{archive}/dev/results.csv)", "",
                  "| 配置 | 获证 | 新增 | 丢失 | 累计秒 | 查询 |",
                  "| --- | ---: | ---: | ---: | ---: | ---: |"]
        for name, group in groups.items():
            ok = proofs[name]
            if len(ok) != audit["proofs"][name]:
                raise ValueError("archived proof count mismatch")
            seconds = sum(float(r["elapsed_ms"]) for r in group.values()) / 1000
            queries = sum(int(r["queries"]) for r in group.values())
            lines.append(f"| {METHODS[name]} | {len(ok)}/828 | {len(ok-base)} | {len(base-ok)} | "
                         f"{seconds:.3f} | {queries:,} |")
            options = {"modular": "off", "affine": "off", "phase_equalities": False,
                       **config["profiles"][name]}
            if seen.setdefault(name, options) != options:
                raise ValueError("different options under one name")
        lines.append("")
    return "\n".join(lines), {METHODS[k]: v for k, v in seen.items()}
