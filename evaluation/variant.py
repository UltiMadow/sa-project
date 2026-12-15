"""Run a named LoopInv configuration on one JSON loop, with the benchmark budgets."""

import argparse
import json
from pathlib import Path

from loopinv import m41, m42bc, model, suites
from .catalog import METHODS

OPTIONS = suites.ROOT.parent / "generalization" / "variants.json"


def profiles():
    return json.loads(OPTIONS.read_text(encoding="utf-8"))


def solve(spec, name):
    options = profiles()[name]
    item = m41.Input("single", "loop", "", "unclassified", spec)
    row, _ = m42bc.measure(item, name, mode=options["templates"], offsets=options["derived_offsets"],
                           stage_policy=options["stage_policy"], property_candidates=options["property_candidates"],
                           modular=options["modular"], affine=options["affine"],
                           phase_equalities=options["phase_equalities"])
    return {k: row[k] for k in ("profile", "status", "reason", "invariant", "rounds", "queries", "elapsed_ms")}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("loop", type=Path)
    parser.add_argument("--method", choices=tuple(profiles()), default=METHODS["M6.3"])
    args = parser.parse_args()
    print(json.dumps(solve(model.read_spec(args.loop), args.method), indent=2, ensure_ascii=False))
