"""Serial sensitivity check for decisions that differ within an offset policy."""

from __future__ import annotations

import argparse
import csv
import json
from collections import defaultdict
from pathlib import Path

from . import m41
from .m41_report import audit_profiles
from .m42bc import OUTPUT, PROFILES, evaluate, settings
from .m42bc_report import summary, validate
from .suites import dump


def disagreements(rows) -> set:
    statuses = defaultdict(set)
    for row in rows:
        key = row["split"], row["case"], row["coefficient"]
        offset = PROFILES[row["profile"]][1]
        statuses[key, offset].add(row["status"])
    return {key for (key, _), values in statuses.items() if len(values) > 1}


def repeat(root: Path, audit_only: bool) -> None:
    source, dest = root / "dev", root / "serial"
    config = settings(False)
    original = json.loads((source / "config.json").read_text(encoding="utf-8"))
    path = source / "results.csv"
    if (any(original[k] != v for k, v in config.items()) or m41.digest(path) != original["csv_sha256"]):
        raise ValueError("source experiment mismatch")
    config.update(source_sha256=original["csv_sha256"])
    with path.open(encoding="utf-8", newline="") as file:
        selected = disagreements(csv.DictReader(file))
    if not selected:
        print("No within-policy differences.")
        return
    if not audit_only:
        m41.run_profiles(dest, 1, config, evaluate, selected=selected)
    recorded = json.loads((dest / "config.json").read_text(encoding="utf-8"))
    data, report = audit_profiles(dest, recorded, dict(config, workers=1), validate, selected=selected)
    if audit_only:
        dest = OUTPUT / "recheck" / "serial"
    dump(dest / "audit.json", report)
    text = summary(data, 1, False).replace("开发集对照", "同一常数限制下判定不同的输入串行复测", 1)
    (dest / "comparison.md").write_text(text, encoding="utf-8")
    print(report)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--results", type=Path, default=OUTPUT)
    parser.add_argument("--audit-only", action="store_true")
    args = parser.parse_args()
    repeat(args.results, args.audit_only)
