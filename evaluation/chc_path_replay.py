"""Reconstruct first coverage and replay abstract paths on the development inputs."""

import argparse
from pathlib import Path
from time import monotonic

from loopinv import chc
from loopinv.context_path import check_path
from loopinv.ice import Budget
from loopinv.provenance import History

from . import chc_paths as data
from .chc_path_probes import counterfactual
from .chc_strong_details import collision

LIMIT = 10_000


def describe(history, link, *, at_use=False):
    bank = history.bank
    points = history.supports(link, at_use=at_use)
    return collision(dict(boolean=history.loop.bool_slots, chosen=bank.bits, axes=bank.axes,
                          cuts=bank.cuts, points=sorted(points), bad=link.demand))


def replay(task):
    h, raw, row = task
    log = row["log"]
    if row["stop"] != "collision":
        return dict(sha256=h, result="no-hit", stop=row["stop"])
    program = chc.parse_chc(raw.decode())
    budget = Budget(LIMIT)
    result = check_path(program, log, budget)
    metrics = dict(queries=budget.queries["verification"], ms=round(1000*(monotonic()-budget.started),3))
    history = History(program.loop, log)
    if result["result"] == "spurious":
        result["probe"] = counterfactual(history, result["loss"])
    links = []
    for link in history.path():
        item = link.version
        at_cover = describe(history, link)
        at_use = describe(history, link, at_use=True)
        links.append(dict(event=item.number, kind=item.kind, index=item.index, used_at=link.used_at,
                          op=item.operation, point=item.point, demand=link.demand, key=item.key,
                          old=item.old, levels=item.levels, separation=at_cover["separation"],
                          example=at_cover["example"], points=at_cover["points"],
                          use_separation=at_use["separation"], use_example=at_use["example"],
                          use_points=at_use["points"]))
    return dict(sha256=h, **metrics, **result, path=links)


def run(root, workers):
    inputs = data.dev()
    for name in data.MODES:
        logs = data.read(root/(name+".jsonl"))
        tasks = [(h, inputs[h], logs[h]) for h in sorted(inputs)]
        rows = data.parallel(replay, tasks, workers)
        data.save(root/(name+"-checks.jsonl"), rows)
        print(name, len(rows), "paths checked")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=data.OUT)
    parser.add_argument("--workers", type=int, default=6)
    args = parser.parse_args()
    run(args.output, args.workers)
