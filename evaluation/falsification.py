"""Paired development runs. Neither the solver nor its worker receives a reference answer."""

from __future__ import annotations

import argparse
import json
import sys
from functools import partial
from pathlib import Path

from loopinv import m5, m41
from loopinv.model import parse_loop
from loopinv.verify import BASE, BMC, OPTIONS, RECOVER, solve, summarize
from . import pinned

OUTPUT = Path("build/falsification")
TIMEOUT = 10000
DEPTH = 100


def inputs(suite):
    if suite == "regression":
        yield from m41.development_inputs()
        yield from m5.synthetic_inputs()
    elif suite == "dev":
        from .synthetic import load_cases
        for item in load_cases("dev"):
            yield m41.Input(item["family"], item["name"], "", "", item["spec"])
    else:
        raise ValueError(suite)


def evaluate(task, *, archive):
    item, method = task
    if method == BASE:
        sys.path.insert(0, archive)
        from frozen_loopinv.model import parse_loop as parse_frozen
        from frozen_loopinv.synthesis import synthesize
        loop = parse_frozen(item.spec)
        result = summarize(loop, synthesize(loop, **OPTIONS, timeout_ms=TIMEOUT))
    else:
        result = solve(parse_loop(item.spec), method, timeout_ms=TIMEOUT, max_depth=DEPTH)
    trace = result.pop("trace")
    return dict(split=item.split, case=item.name, coefficient=item.coefficient, profile=method,
                **result, trace=json.dumps(trace, separators=(",", ":")) if trace else "")


def profiles_for(suite):
    profiles = {BASE: dict(**OPTIONS, commit=pinned.COMMIT, source_sha256=pinned.SOURCE_SHA256),
                RECOVER: dict(**OPTIONS, recover_traces=True)}
    if suite == "dev":
        profiles[BMC] = dict(max_depth=DEPTH)
    return profiles


def run(suite, output, workers):
    profiles = profiles_for(suite)
    items = list(inputs(suite))
    for item in items:
        item.expected = ""
    config = dict(suite=suite, timeout_ms=TIMEOUT, profiles=profiles,
                  source_sha256=pinned.fingerprint(Path(m41.__file__).parent),
                  equivalence_queries=sum(i.equivalence_checks for i in items))
    with pinned.package("frozen_loopinv") as folder:
        m41.run_profiles(output / suite, workers, config, partial(evaluate, archive=str(folder.parent)),
                         inputs=items)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("suite", choices=("regression", "dev"))
    parser.add_argument("--output-dir", type=Path, default=OUTPUT)
    parser.add_argument("--workers", type=int, default=8)
    args = parser.parse_args()
    run(args.suite, args.output_dir, args.workers)
