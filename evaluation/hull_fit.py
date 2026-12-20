"""Isolate time spent on polynomial fitting from the end-to-end budget."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys


def worker(h, raw, mode, pkg):
    cmd = [sys.executable, "-I", "-B", __file__, "--child", pkg, mode]
    result = json.loads(subprocess.check_output(cmd, input=raw, timeout=12))
    return dict(sha256=h, method=mode, **result)


def direct(pkg, mode):
    sys.path.insert(0, str(pkg.parent))
    from loopinv import chc, locations, sample_hull, ice
    program = chc.parse_chc(sys.stdin.buffer.read().decode())
    g = locations.Graph(program.loop)
    g.compress(ice.Budget(3000))
    stats = dict(queries=0)
    options = dict(profile=mode)
    answer = sample_hull.attempt(g, ice.Budget(3000), stats, **options)
    if answer:
        program.check_invariant(answer[1])
    print(json.dumps(dict(stats=stats, proof=answer[1] if answer else None)))


def study(folder, run):
    from loopinv.chc import parse_chc
    from .hull_trials import inputs, stage, write_csv
    info, raw, _ = inputs("poly")
    cfg = json.loads((folder/"config.json").read_text())
    modes = cfg["methods"][2:]
    if cfg["group"] != "poly" or set(modes) not in ({"input-hull", "rank-hull"}, {"rank-hull", "lean-hull"}):
        raise ValueError("wrong comparison")
    tasks = [(h, raw[h], m) for h in sorted(info) if info[h]["label"] == "sat" for m in modes]
    path = folder/"fit.jsonl"
    if run:
        with stage.layers.snapshot("current") as pkg, path.open("x") as out:
            if {cfg["source"][m] for m in modes} != {stage.pinned.fingerprint(pkg)}:
                raise ValueError("expected exact measured source")
            cpus = [[i] for i in sorted(os.sched_getaffinity(0))[:6]]
            for r in stage.run.blocks(tasks, cpus, worker, pkg):
                out.write(json.dumps(r, separators=(",", ":"))+"\n")
    records = list(map(json.loads, path.read_text().splitlines()))
    results = {(r["sha256"], r["method"]): r for r in records}
    if len(results) != len(tasks) or len(records) != len(tasks):
        raise ValueError("missing or duplicate probe")
    rows = []
    for h, b, m in tasks:
        r = results[h, m]
        stats = r["stats"]
        if bool(r["proof"]) != (stats["sample_stop"] == "proved"):
            raise ValueError("missing evidence")
        if r["proof"]:
            parse_chc(b.decode()).check_invariant(r["proof"])
        rows.append(dict(input=info[h]["input"], method=m, stop=stats["sample_stop"],
                         training=stats.get("fit_rows", 0), kept=stats.get("fit_kept", 0),
                         fitting_ms=round(stats.get("fit_ms", 0), 3), total_ms=stats["sample_ms"],
                         queries=stats["queries"], repairs=stats.get("sample_repairs", 0)))
    if "lean-hull" in modes:
        for row, (h, _, m) in zip(rows, tasks, strict=True):
            row["omitted_signs"] = results[h,m]["stats"].get("omitted_signs",0)
    write_csv(folder, "fit.csv", rows, run)
    for m in modes:
        rs = [r for r in rows if r["method"] == m]
        print(m, sum(r["stop"] == "proved" for r in rs),
              {k: round(sum(r[k] for r in rs), 2) for k in list(rs[0])[3:]})


if __name__ == "__main__":
    if sys.argv[1:2] == ["--child"]:
        direct(Path(sys.argv[2]), sys.argv[3])
    else:
        parser = argparse.ArgumentParser(description=__doc__)
        parser.add_argument("folder", type=Path)
        parser.add_argument("--run", action="store_true")
        args = parser.parse_args()
        study(args.folder, args.run)
