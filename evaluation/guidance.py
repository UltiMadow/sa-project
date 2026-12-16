"""Compare completions on identical ICE histories and remaining budgets."""

from __future__ import annotations

import argparse
import csv
import json
import math
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from loopinv import m41
from loopinv.acceleration import (ACCEL_MODES, ACCEL_MS, ACCEL_FRACTION, MAX_PHASES,
                                  MAX_REFINEMENTS, MAX_WORDS, accelerated_bmc)
from loopinv.depth import SCHEDULED_MODES
from loopinv.guided import GUIDE_FRACTION, MAX_ENDPOINTS, guided_bmc
from loopinv.history import Snapshot
from loopinv.suites import dump
from . import history_run as ice
from . import pinned, reachability

NAMES = dict(plain="LoopInv (Trace Recovery + BMC)", prefix="LoopInv (Prefix Guidance)",
             suffix="LoopInv (Suffix Guidance)", bidirectional="LoopInv (Bidirectional Guidance)")
STRATEGIES = tuple(NAMES)
DEPTH_NAMES = {k: NAMES[k] for k in ("plain", "bidirectional")}
DEPTH_NAMES["depth-symbolic"] = "LoopInv (Depth Guidance, Symbolic)"
DEPTH_NAMES["depth"] = "LoopInv (Depth Guidance)"
RELATION_NAMES = {k: DEPTH_NAMES[k] for k in ("plain", "depth")}
RELATION_NAMES["relation-prune"] = "LoopInv (Relation Pruning)"
RELATION_NAMES["relation"] = "LoopInv (Relation Guidance)"
ACCEL_NAMES = {k: RELATION_NAMES[k] for k in ("plain", "relation")}
ACCEL_NAMES["accelerate-single"] = "LoopInv (Single-Phase Acceleration)"
ACCEL_NAMES["accelerate"] = "LoopInv (Multi-Phase Acceleration)"
ACCEL_CONFIG = dict(max_phases=MAX_PHASES, max_words=MAX_WORDS, max_refinements=MAX_REFINEMENTS,
                    max_ms=ACCEL_MS, fraction=ACCEL_FRACTION)
ALL_NAMES = NAMES | DEPTH_NAMES | RELATION_NAMES | ACCEL_NAMES
HISTORIES = Path("benchmarks/guidance")
FIELDS = ("suite", "case", "profile", "status", "via", "reason", "ice_ms", "search_ms", "elapsed_ms",
          "ice_queries", "queries", "guided_queries", "guided_unsat", "guided_ms", "guide_stop",
          "starts", "ends", "plain_queries", "last_unsat", "prefix", "gap", "suffix", "depth",
          "replay_ms", "trace")


def load_histories(root):
    config = json.loads((root / "collection.json").read_text())
    if (config["histories_sha256"] != m41.digest(root / "histories.json")
            or config["ice_ms"] != ice.ICE_MS or config["options"] != json.loads(json.dumps(ice.OPTIONS))):
        raise ValueError("ICE collection changed")
    histories = json.loads((root / "histories.json").read_text())
    if set(histories) != {c["suite"] + "/" + c["name"] for c in ice.inputs()}:
        raise ValueError("incomplete ICE collection")
    return histories


def search(job):
    loop = reachability.parse(job["spec"])
    history = Snapshot.load(loop, job["snapshot"])
    complete = accelerated_bmc if job["strategy"] in ACCEL_MODES else guided_bmc
    return complete(loop, history, job["strategy"], timeout_ms=job["remaining_ms"],
                    fallback=job.get("fallback", True))


def evaluate(task, *, fallback=True):
    case, first, strategy = task
    key = dict(suite=case["suite"], case=case["name"], profile=ALL_NAMES[strategy],
               ice_ms=first.get("elapsed_ms"), ice_queries=first.get("queries"))
    if first["status"] != "UNKNOWN":
        # These are shared outcomes, not successes credited to the guidance strategies.
        return dict(**key, status=first["status"], via="ice", reason=first["reason"],
                    elapsed_ms=first.get("elapsed_ms"), depth=(first.get("trace") or {}).get("depth"))
    remaining = math.floor(ice.TOTAL_MS - first["elapsed_ms"])
    job = dict(spec=case["spec"], snapshot=first["snapshot"], strategy=strategy,
               remaining_ms=remaining, fallback=fallback)
    answer = ice.isolate("evaluation.guidance", job, timeout=20)
    if answer["status"] == "ERROR":
        return dict(**key, status="ERROR", via="error", reason=answer["reason"])
    trace = answer.pop("trace")
    answer.pop("graph")
    answer.pop("strategy")
    for field in ("progress", "predicted_gaps", "relations", "acceleration"):
        if field in answer:
            answer[field] = json.dumps(answer[field], separators=(",", ":"))
    duration = answer.pop("elapsed_ms")
    return dict(**key, **answer, search_ms=duration, elapsed_ms=round(first["elapsed_ms"]+duration, 3),
                trace=json.dumps(trace, separators=(",", ":")) if trace else "")


def run(root, workers, *, depth=False, relation=False, acceleration=False):
    source = HISTORIES if depth or relation or acceleration else root
    names = ACCEL_NAMES if acceleration else RELATION_NAMES if relation else DEPTH_NAMES if depth else NAMES
    strategies = tuple(names)
    fields = FIELDS + ("progress", "predicted_gaps") if depth or relation or acceleration else FIELDS
    if relation or acceleration:
        fields += ("relations",)
    if acceleration:
        fields += ("acceleration",)
    histories = load_histories(source)
    if (depth or relation or acceleration) and source.resolve() == root.resolve():
        raise ValueError("write measurements to a separate directory")
    root.mkdir(parents=True, exist_ok=True)
    tasks = []
    for i, case in enumerate(ice.inputs()):
        first = histories[case["suite"] + "/" + case["name"]]
        for j in range(len(strategies)):
            tasks.append((case, first, strategies[(i+j) % len(strategies)]))
    temp = root / "results.partial.csv"
    with temp.open("w", encoding="utf-8", newline="") as f, ThreadPoolExecutor(workers) as pool:
        writer = csv.DictWriter(f, fieldnames=fields, lineterminator="\n")
        writer.writeheader()
        for i, row in enumerate(pool.map(evaluate, tasks), 1):
            writer.writerow(row)
            if i % 40 == 0 or i == len(tasks):
                f.flush()
                print(f"{i}/{len(tasks)} {row['suite']} {row['case']}", flush=True)
    temp.replace(root / "results.csv")
    extra = {"acceleration": ACCEL_CONFIG} if acceleration else {}
    dump(root / "config.json", dict(workers=workers, profiles=names, budget_ms=ice.TOTAL_MS, **extra,
                                    max_endpoints=MAX_ENDPOINTS, guide_fraction=GUIDE_FRACTION,
                                    source_sha256=pinned.fingerprint(Path(m41.__file__).parent),
                                    csv_sha256=m41.digest(root / "results.csv"),
                                    collection_sha256=m41.digest(source / "collection.json")))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workers", type=int, default=8)
    parser.add_argument("--worker", action="store_true", help=argparse.SUPPRESS)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--depth", action="store_true", help="reuse archived snapshots for depth guidance")
    mode.add_argument("--relation", action="store_true", help="compare endpoint relations with depth guidance")
    mode.add_argument("--acceleration", action="store_true", help="compare single and multi-phase acceleration")
    parser.add_argument("--output-dir", type=Path)
    args = parser.parse_args()
    if args.worker:
        import resource
        resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
        print(json.dumps(search(json.load(sys.stdin))))
    else:
        dest = Path("build/relation") if args.relation else Path("build/depth") if args.depth else ice.ROOT
        if args.acceleration:
            dest = Path("build/acceleration")
        run(args.output_dir or dest, args.workers, depth=args.depth, relation=args.relation,
            acceleration=args.acceleration)
