"""Extend unresolved context probes and re-run only diagnostic successes unchanged."""
import argparse
import json
import os
from pathlib import Path
import sys

from . import hull_release as release
from .chc_next import stage
from .mixed_budget import cohort
from . import mixed_domain as domain


def selection(cases):
    # Extend the fixed probe only if its outcome is inconclusive. Also recheck
    # full bits in case of a time cutoff (a region cap has separate evidence).
    for s in cases:
        if s["mode"] == "fixed" and s["stop"] not in ("collision", "proved"):
            return "fixed"
        if s["mode"] == "all_bits" and ("time" in s["stop"] or "unknown" in s["stop"]):
            return "all_bits"
    return ""


def longer(h, raw, chosen, mode, pkg):
    sys.path.insert(0, str(pkg.parent))
    from loopinv import chc, contexts
    if Path(chc.__file__).parent != pkg:
        raise ValueError("unexpected solver")
    p = chc.parse_chc(raw.decode(), timeout_ms=30000)
    contexts.MAX_REGIONS, contexts.ROUNDS = 256, 2048
    domain.SLICE = 20000
    result = domain.probe(p, chosen, mode)
    return dict(sha256=h, **result)


def run(folder, workers):
    info, _ = cohort()
    dev = dict(stage.chc26.load_dev())
    tests = {r["sha256"]: r["stages"] for r in
             map(json.loads, (folder/"domain.jsonl").read_text().splitlines())}
    if sorted(tests) != list(info):
        raise ValueError("missing diagnostic records")
    tasks = [(h, dev[h], tests[h][0]["bits"], selection(tests[h])) for h in info if selection(tests[h])]
    repeat = {h for h, cases in tests.items() if any(s["stop"] == "proved" for s in cases)}
    cpus = [[c] for c in sorted(os.sched_getaffinity(0))[:workers]]
    if not cpus or workers < 1:
        raise ValueError("invalid worker count")
    with stage.pinned.package(commit=release.RELEASE, source_sha256=release.SOURCE_SHA) as pkg:
        with (folder/"longer.jsonl").open("x") as out:
            for r in stage.run.blocks(tasks, cpus, longer, pkg):
                out.write(json.dumps(r, separators=(",", ":"))+"\n")
                out.flush()
                if r["stop"] == "proved":
                    repeat.add(r["sha256"])
                print(r["sha256"][:6], r["mode"], r["stop"], r["rounds"], flush=True)
        with (folder/"repeat.jsonl").open("x") as out:
            for i in range(3):
                ids = sorted(repeat)
                rotated = ids[i:]+ids[:i]
                jobs = [(h, dev[h], [release.EARLY], 10000) for h in rotated]
                for row, in stage.run.blocks(jobs, cpus, stage.job, {release.EARLY: pkg}):
                    if row["status"] == "VIOLATED":
                        raise ValueError("unexpected violation")
                    out.write(json.dumps(dict(repeat=i, **row), separators=(",", ":"))+"\n")
                    out.flush()
                    print(i, row["sha256"][:6], row["status"], flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("--workers", type=int, default=10)
    args = parser.parse_args()
    run(args.folder, args.workers)
