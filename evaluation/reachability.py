"""Run the paired AE-VAL development split and Synthetic-Deep-Reachability."""

import argparse
import json
import sys
from functools import partial
from pathlib import Path

from loopinv import golem, m41, model, spacer
from loopinv.verify import BASE, BMC, OPTIONS, RECOVER, solve, summarize
from . import deep, pinned

OUTPUT = Path("build/reachability")
TIMEOUT = 10000
UNBOUNDED_DEPTH = "Incremental BMC (Time Budget)"
SPACER = "Z3 Spacer"
GOLEM = "Golem"
PROFILES = {BASE: dict(**OPTIONS, commit=pinned.COMMIT, sha256=pinned.SOURCE_SHA256),
            RECOVER: dict(**OPTIONS, recover_traces=True),
            BMC: dict(max_depth=100), UNBOUNDED_DEPTH: dict(max_depth=None),
            SPACER: dict(engine="spacer"),
            GOLEM: dict(version=golem.VERSION, engine="spacer", validate=True,
                        sha256=golem.EXECUTABLE_SHA256)}


def directory(suite):
    if suite == "deep":
        return deep.ROOT
    if suite == "aeval":
        from .aeval import ROOT
        return ROOT
    raise ValueError(suite)


def load(suite, filename="dev.json"):
    root = directory(suite)
    manifest = json.loads((root / "manifest.json").read_text())
    path = root / filename
    if m41.digest(path) != manifest["sha256"][filename]:
        raise ValueError("input hash mismatch")
    return json.loads(path.read_text())


def parse(spec, module=model):
    if spec.get("format") == "aeval-smt":
        from .aeval import parse_extended
        return parse_extended(spec, module)
    return module.parse_loop(spec)


def evaluate(task, *, archive):
    item, method = task
    if method == BASE:
        sys.path.insert(0, archive)
        from frozen_loopinv import model as frozen
        from frozen_loopinv.synthesis import synthesize
        loop = parse(item.spec, frozen)
        answer = summarize(loop, synthesize(loop, **OPTIONS, timeout_ms=TIMEOUT))
    else:
        loop = parse(item.spec)
        if method in (RECOVER, BMC, UNBOUNDED_DEPTH):
            answer = solve(loop, RECOVER if method == RECOVER else BMC, timeout_ms=TIMEOUT,
                           max_depth=sys.maxsize-1 if method == UNBOUNDED_DEPTH else 100)
        else:
            if method == SPACER:
                result = spacer.check_safety(loop, TIMEOUT)
            elif method == GOLEM:
                result = golem.solve(loop, golem.BINARY, item.name, None, TIMEOUT)
            else:
                raise ValueError(method)
            answer = dict(status=result.status, reason=result.reason, elapsed_ms=round(result.elapsed_ms, 3),
                          invariant=getattr(result, "invariant", ""))
    if answer["elapsed_ms"] > TIMEOUT and answer["status"] in ("PROVED", "VIOLATED"):
        answer.update(status="UNKNOWN", reason="time budget exhausted", trace=None, invariant="")
    trace = answer.get("trace")
    return dict(split=item.split, case=item.name, profile=method, status=answer["status"],
                reason=answer["reason"], elapsed_ms=answer["elapsed_ms"], rounds=answer.get("rounds"),
                queries=answer.get("queries"), last_unsat=answer.get("last_unsat"),
                replay_ms=answer.get("replay_ms"), invariant=answer["invariant"],
                trace=json.dumps(trace, separators=(",", ":")) if trace else "")


def run(suite, output, workers):
    golem.check_binary(golem.BINARY)
    items = [m41.Input(c["family"], c["name"], "", "", c["spec"]) for c in load(suite)]
    config = dict(suite=suite, profiles=PROFILES, timeout_ms=TIMEOUT,
                  inputs_sha256=m41.digest(directory(suite) / "dev.json"),
                  source_sha256=pinned.fingerprint(Path(m41.__file__).parent),
                  runner_sha256=m41.digest(Path(__file__)))
    with pinned.package("frozen_loopinv") as package:
        from . import isolated
        if suite == "aeval":
            config.update(isolation_sha256=m41.digest(Path(isolated.__file__)),
                          importer_sha256=m41.digest(directory(suite) / "manifest.json"))
        worker = partial(isolated.guarded if suite == "aeval" else evaluate, archive=str(package.parent))
        m41.run_profiles(output / suite, workers, config, worker, inputs=items)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("suite", choices=("deep", "aeval"))
    parser.add_argument("--workers", type=int, default=8)
    parser.add_argument("--output-dir", type=Path, default=OUTPUT)
    args = parser.parse_args()
    run(args.suite, args.output_dir, args.workers)
