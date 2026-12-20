"""Compare direct template choices separately from the synthetic timed runs."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys

from . import chc_hull_probe as probe
from . import polynomial_eval as bench
from .chc_deep_gap_report import write_csv
from .chc_next import report, stage


def execute(h, raw, mode, pkg):
    cmd = [sys.executable, "-I", "-B", probe.__file__, "--child", pkg, mode]
    row = json.loads(subprocess.check_output(cmd, input=raw, timeout=15))
    return dict(sha256=h, mode=mode, **row)


def study(folder, run):
    from .polynomial_suite import suite
    from loopinv.chc import parse_chc

    inputs = suite(folder)
    data = bench.audit(folder, inputs)
    safe = {h: (case, raw) for h, (case, raw) in inputs.items() if not case.bug}
    tasks = [(h, raw, m) for h, (_, raw) in safe.items() for m in probe.MODES]
    path = folder/"templates.jsonl"
    if run:
        cpus = sorted(os.sched_getaffinity(0))[:6]
        with (stage.pinned.package(commit=bench.HULL, source_sha256=bench.DIGEST) as pkg,
              path.open("x") as out):
            for record in stage.run.blocks(tasks, [[c] for c in cpus], execute, pkg):
                out.write(json.dumps(record, separators=(",", ":"))+"\n")
    records = list(map(json.loads, path.read_text().splitlines()))
    by_key = {(r["sha256"], r["mode"]): r for r in records}
    if len(records) != len(tasks) or set(by_key) != {(h, m) for h, _, m in tasks}:
        raise ValueError("missing or unexpected direct study")
    rows = []
    for h, raw, m in tasks:
        r = by_key[h, m]
        s, model = r["stats"], r["proof"]
        if bool(model) != (s["sample_stop"] == "proved"):
            raise ValueError("missing or unexpected evidence")
        if model:
            parse_chc(raw.decode()).check_invariant(model)
        rows.append(dict(name=safe[h][0].name, mode=m, status=s["sample_stop"],
                         end_to_end=data[bench.NEW][h]["status"], ms=s["sample_ms"],
                         products=s.get("sample_products"), points=s.get("sample_points"),
                         repairs=s.get("sample_repairs"), queries=s["queries"]))
    write_csv(folder, "templates.csv", rows, run)
    for m in probe.MODES:
        success = [r for r in rows if r["mode"] == m and r["status"] == "proved"]
        print(m, len(success), "proved,", sum(r["end_to_end"] != report.P for r in success),
              "among primary misses")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("--run", action="store_true")
    args = parser.parse_args()
    study(args.folder, args.run)
