"""Resolve remaining oversized full-control outputs and censored focus paths."""
import argparse
import csv
import json
import os
from pathlib import Path
import sys

from . import hull_release as release
from .chc_next import stage
from .mixed_budget import cohort
from .mixed_limits import work
from .mixed_records import cases, index, records
from .mixed_signatures import search


def select(folder, info, ext):
    links = index(records(folder, "bridges"), info)
    groups = cases(folder, info)
    with (folder/"model_checks.csv").open() as f:
        fits = {r["sha256"] for r in csv.DictReader(f) if r["full"]=="fits"}
    todo = {}
    for h, group in groups.items():
        if any(s["stop"]=="proved" for s in group["stages"]):
            continue
        if any(s["mode"]=="all_bits" and s["stop"]=="large guarded certificate" for s in group["stages"]):
            todo[h] = "all_bits"
        elif ext[h] and h not in fits and links[h]["full"]["stop"]=="time limit":
            todo[h] = "path"
    return todo


def job(h, raw, mode, pkg):
    if mode == "all_bits":
        return work(h, raw, mode, (), pkg)
    sys.path.insert(0, str(pkg.parent))
    from loopinv import chc, contexts
    if Path(chc.__file__).parent != pkg:
        raise ValueError("wrong solver version")
    loop = chc.parse_chc(raw.decode()).loop
    bank = contexts.Regions(loop, ())
    return dict(sha256=h, mode="path", **search(loop, bank, loop.bool_slots, limit=45000, depth=32))


def run(folder):
    info, ext = cohort()
    dev = dict(stage.chc26.load_dev())
    todo = select(folder, info, ext)
    cpus = [[c] for c in sorted(os.sched_getaffinity(0))[:8]]
    tasks = [(h, dev[h], mode) for h, mode in todo.items()]
    with (stage.pinned.package(commit=release.RELEASE, source_sha256=release.SOURCE_SHA) as pkg,
          (folder/"followup.jsonl").open("x") as out):
        for r in stage.run.blocks(tasks, cpus, job, pkg):
            out.write(json.dumps(r, separators=(",", ":"))+"\n")
            out.flush()
            print(r["sha256"][:5], r["mode"], r["stop"], r.get("depth", r.get("through")),
                  len(r.get("proof","")), flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    run(parser.parse_args().folder)
