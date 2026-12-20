"""Inspect residual caps with fixed atoms. Recheck oversized formulas on raw rules."""
import argparse
import ast
import json
import os
from pathlib import Path
import sys

import z3

from . import hull_release as release
from .chc_next import stage
from . import mixed_domain as domain
from .mixed_budget import cohort


def work(h, raw, mode, bits, pkg):
    sys.path.insert(0, str(pkg.parent))
    from loopinv import chc, contexts, ranked
    if Path(chc.__file__).parent != pkg:
        raise ValueError("wrong solver version")
    p = chc.parse_chc(raw.decode(), timeout_ms=30000)
    # Only remove the output-size check in this instrumented process.
    # domain.probe validates the actual serialized result against every CHC.
    def emit(loop, inv, budget, *, memoize=False):
        text = ast.unparse(ranked._syntax(z3.simplify(inv), set(loop.state), memoize=memoize))
        return ranked.REASON, text

    contexts.MAX_REGIONS, contexts.ROUNDS = 512, 8192
    contexts.certificate = emit
    domain.SLICE = 60000
    r = domain.probe(p, bits, mode)
    return dict(sha256=h, **r)


def run(folder, workers):
    info, _ = cohort()
    dev = dict(stage.chc26.load_dev())
    tasks = []
    for r in map(json.loads, (folder/"longer.jsonl").read_text().splitlines()):
        h = r["sha256"]
        if h not in info:
            raise ValueError("unexpected item")
        if r["stop"] not in ("collision", "proved"):
            tasks.append((h, dev[h], r["mode"], r["bits"]))
    cpus = [[c] for c in sorted(os.sched_getaffinity(0))[:workers]]
    if not cpus or workers < 1:
        raise ValueError("invalid worker count")
    with (stage.pinned.package(commit=release.RELEASE, source_sha256=release.SOURCE_SHA) as pkg,
          (folder/"limits.jsonl").open("x") as out):
        for r in stage.run.blocks(tasks, cpus, work, pkg):
            out.write(json.dumps(r, separators=(",", ":"))+"\n")
            out.flush()
            print(r["sha256"][:5], r["mode"], r["stop"], r["rounds"], r["regions"],
                  len(r.get("proof","")), flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("--workers", type=int, default=5)
    args = parser.parse_args()
    run(args.folder, args.workers)
