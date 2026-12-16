"""Alternating serial diagnostics for timing, native failures and the long witness."""

import argparse
import json
from pathlib import Path

from loopinv import m41
from loopinv.suites import dump
from . import pinned, reachability
from . import scheduling as run
from . import scheduling_report as report

SELECTED = {
    "dev": [("aeval", f"split_{i}_a", "") for i in (21, 32, 52)] + [("deep", "phases_100000_b", "")],
    "regression": [("challenge", "mixed_2_5", "3")],
}
METHODS = ("recover", "accelerate", "schedule-fixed", "schedule")


def selected():
    for suite, names in SELECTED.items():
        cases = list(run.inputs(suite))
        labels = report.references(suite, cases)
        index = {report.key(c): c for c in cases}
        for k in names:
            yield index[k], labels[k]


def tasks():
    for c, expected in selected():
        for trial, methods in enumerate((METHODS, METHODS[::-1]), 1):
            for method in methods:
                yield trial, c, method, expected


def run_serial(path):
    rows = []
    for trial, c, m, _ in tasks():
        row = run.evaluate((c, m))
        rows.append(dict(trial=trial, **row))
        print(trial, c["name"], m, row["status"], row["elapsed_ms"], flush=True)
    archive = dict(workers=1, timeout_ms=run.TOTAL_MS, rows=rows,
                   source_sha256=pinned.fingerprint(Path(m41.__file__).parent))
    check(archive)
    dump(path, archive)


def check(archive):
    if archive["workers"] != 1 or archive["timeout_ms"] != run.TOTAL_MS:
        raise ValueError("incorrect serial configuration")
    for row, (trial, c, m, expected) in zip(archive["rows"], tasks(), strict=True):
        if (row["trial"] != trial or row["method"] != m
                or (row["suite"], row["case"], row["coefficient"]) != report.key(c)):
            raise ValueError("incorrect serial input or order")
        report.validate(reachability.parse(c["spec"]), {k: row.get(k, "") for k in run.FIELDS}, expected)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    command = parser.add_mutually_exclusive_group(required=True)
    command.add_argument("--output", type=Path)
    command.add_argument("--check", type=Path)
    args = parser.parse_args()
    if args.check:
        check(json.loads(args.check.read_text()))
    else:
        run_serial(args.output)
