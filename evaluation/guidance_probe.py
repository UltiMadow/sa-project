"""Recheck selected unresolved inputs at fixed concurrency, with or without fallback."""

import argparse
from concurrent.futures import ThreadPoolExecutor
from functools import partial
from pathlib import Path

from loopinv import m41
from loopinv.graph import CounterexampleGraph
from loopinv.history import Snapshot
from loopinv.suites import dump
from . import guidance, history_run as ice, reachability
from .acceleration_audit import validate_acceleration
from .guidance_report import validate_join, validate_prediction


def run(root, keys, output, *, fallback=False, workers=4, depth=False, relation=False, acceleration=False):
    histories = guidance.load_histories(root)
    inputs = {c["suite"] + "/" + c["name"]: c for c in ice.inputs()}
    if not keys or any(k not in inputs or histories[k]["status"] != "UNKNOWN" for k in keys):
        raise ValueError("select inputs still unresolved after ICE")
    strategies = guidance.DEPTH_NAMES if depth else guidance.STRATEGIES
    if relation:
        strategies = guidance.RELATION_NAMES
    if acceleration:
        strategies = ("relation", "accelerate")
    tasks = [(inputs[k], histories[k], method) for k in keys for method in strategies]
    rows = []
    with ThreadPoolExecutor(workers) as pool:
        answers = pool.map(partial(guidance.evaluate, fallback=fallback), tasks)
        for (case, first, method), row in zip(tasks, answers, strict=True):
            if row["status"] == "VIOLATED":
                loop = reachability.parse(case["spec"])
                snapshot = Snapshot.load(loop, first["snapshot"])
                snapshot.validate(loop)
                graph = CounterexampleGraph(snapshot.examples)
                if method in guidance.ACCEL_MODES:
                    validate_acceleration(loop, graph, method, row)
                if row["via"] != "accelerated":
                    actual = "relation" if method in guidance.ACCEL_MODES else method
                    if actual in guidance.SCHEDULED_MODES:
                        validate_prediction(loop, graph, row, actual)
                    validate_join(loop, graph, actual, row)
            if not fallback and row["via"] == "fallback":
                raise ValueError("unexpected fallback")
            row.pop("trace", None)
            rows.append(row)
            print(case["name"], method, row["status"], row.get("queries"), row.get("elapsed_ms"), flush=True)
    dump(output, dict(workers=workers, fallback=fallback, budget_ms=ice.TOTAL_MS,
                      collection_sha256=m41.digest(root / "collection.json"), rows=rows))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("cases", nargs="+", help="suite/name keys from graphs.csv")
    parser.add_argument("--results", type=Path, default=Path("benchmarks/guidance"))
    parser.add_argument("--fallback", action="store_true", help="keep the standard one-third guided slice")
    parser.add_argument("--workers", type=int, default=4)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--depth", action="store_true", help="use the depth comparison profiles")
    mode.add_argument("--relation", action="store_true", help="use the relation comparison profiles")
    mode.add_argument("--acceleration", action="store_true", help="compare relation and multi-phase search")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    dest = Path("build/relation") if args.relation else Path("build/depth") if args.depth else ice.ROOT
    if args.acceleration:
        dest = Path("build/acceleration")
    output = args.output or dest / ("probe-fallback.json" if args.fallback else "probe.json")
    run(args.results, args.cases, output, fallback=args.fallback, workers=args.workers, depth=args.depth,
        relation=args.relation, acceleration=args.acceleration)
