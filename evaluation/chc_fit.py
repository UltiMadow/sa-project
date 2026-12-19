"""Recompute candidate experiments on the 43 historical natural paths."""

import argparse
import csv
from pathlib import Path

from loopinv import chc, separators
from loopinv.ice import Budget
from loopinv.provenance import History

from . import chc_paths as source


def measure(program, info, log, check):
    history = History(program.loop,log)
    frontier = check["probe"]["frontier"]
    depth = frontier["depth"]
    link = history.path()[depth]
    points = history.supports(link,at_use=True)
    bank, demand = history.bank,link.demand
    budget = Budget(10_000)
    options = list(separators.pairs(bank,points,demand,budget))
    for clause in options:
        if clause.holds(demand) or not all(map(clause.holds,points)):
            raise ValueError("invalid fit")
    if bool(options) != bool(frontier["pair_use"]):
        raise ValueError("disagrees with historical feasibility")
    return dict(sha256=info["sha256"],input=info["input"],group=info["collision_separation"],
                depth=depth, supports=len(points), candidates=len(options),
                first=options[0].text() if options else "")


def run(output, evaluate=measure):
    selected,_ = source.targets()
    logs = source.read(source.ARCHIVE/"natural.jsonl")
    checks = source.read(source.ARCHIVE/"natural-checks.jsonl")
    rows = []
    for h,raw in sorted(source.dev().items()):
        rows.append(evaluate(chc.parse_chc(raw.decode()),selected[h],logs[h]["log"],checks[h]))
    output.parent.mkdir(parents=True,exist_ok=True)
    with output.open("w") as f:
        writer = csv.DictWriter(f,fieldnames=list(rows[0]),lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)
    for group in (rows,[r for r in rows if r["group"]=="same-point"]):
        print(len(group), "inputs, fits", sum(bool(r["candidates"]) for r in group),
              "alternatives",sum(r["candidates"]>1 for r in group), "total",sum(r["candidates"] for r in group))


def cli(evaluate, name):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output",type=Path,default=source.OUT.parent/"fit"/(name+".csv"))
    run(parser.parse_args().output,evaluate)


if __name__ == "__main__":
    cli(measure,"pairs")
