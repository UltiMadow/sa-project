"""Serial reproduction of development errors. Never replace original scores."""

import argparse
import csv
import sys
import tempfile
from pathlib import Path

from . import chc_baseline as bench, chc_report as report, pinned
from .chc26 import load_dev

LIMITS = (1, 4)
FIELDS = ("sha256", "method", "limit_gib", "status", "elapsed_ms", "reason", "evidence")


def selected(table):
    return [(h, method) for h, group in table.items() for method in bench.METHODS
            if group[method]["status"] == "ERROR"]


def retry(inputs, tasks, package, z3_bin, golem_bin):
    for digest, method in tasks:
        with tempfile.TemporaryDirectory(prefix="chc-retry-") as folder:
            path = Path(folder) / "input.smt2"
            path.write_bytes(inputs[digest])
            for limit in LIMITS:
                cmd = bench.command(method, package, path, z3_bin, golem_bin)
                cmd[cmd.index(f"--as={bench.LIMIT_AS}")] = f"--as={limit * 1024**3}"
                row = bench.measure(cmd, method, path.parent)
                row["reason"] = row["reason"].replace(str(bench.ROOT), "<project>")
                yield dict(sha256=digest, method=method, limit_gib=limit, status=row["status"],
                           elapsed_ms=row["elapsed_ms"], reason=row["reason"], evidence=row.get("evidence", ""))


def check(table, rows):
    expected = {(h, method, limit) for h, method in selected(table) for limit in LIMITS}
    for row in rows:
        key = row["sha256"], row["method"], int(row["limit_gib"])
        if (key not in expected or row["status"] not in report.STATES
                or not 0 < float(row["elapsed_ms"]) <= bench.LIMIT_MS):
            raise ValueError("unexpected diagnostic result")
        expected.remove(key)
    if expected:
        raise ValueError("incomplete diagnostic results")


def run(root, output):
    from loopinv import golem
    config, _, table = report.load(root)
    z3_bin = Path(sys.executable).parent / "z3"
    golem_bin = (bench.ROOT / golem.BINARY).resolve()
    if bench.sha(z3_bin) != config["z3_sha256"] or bench.sha(golem_bin) != config["golem_sha256"]:
        raise ValueError("baseline binary changed")
    tasks = selected(table)
    required = {h for h, _ in tasks}
    inputs = {h: raw for h, raw in load_dev() if h in required}
    if output.resolve() in [(root / f).resolve() for f in
                            ("results.csv", "config.json", "references.csv", "RESULTS.md", "SHA256SUMS")]:
        raise ValueError("choose a separate diagnostic output")
    with pinned.package(commit=bench.COMMIT, source_sha256=bench.SOURCE) as package:
        rows = list(retry(inputs, tasks, package, z3_bin, golem_bin))
    check(table, rows)
    output.parent.mkdir(parents=True, exist_ok=True)
    with output.open("x", newline="", encoding="utf-8") as stream:
        writer = csv.DictWriter(stream, FIELDS, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)
    print(f"Reproduced {len(tasks)} process errors at {LIMITS} GiB, {output}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run", type=Path, default=report.ARCHIVE)
    parser.add_argument("--output", type=Path, default=bench.OUT / "diagnostics.csv")
    args = parser.parse_args()
    run(args.run, args.output)
