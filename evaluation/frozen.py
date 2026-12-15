"""Run the frozen M6.3 and B2.2 baselines on both reserved Code2Inv splits."""

from __future__ import annotations

import argparse
import json
from dataclasses import asdict
from functools import partial
from pathlib import Path

from loopinv import golem, ice_dt, m41, m63, spacer, suites
from loopinv.benchmark import read_manifest
from loopinv.model import parse_loop
from loopinv.shear import Shear, generate_verified

from .pinned import COMMIT, SOURCE_SHA256, fingerprint

MANIFESTS = {
    "extended-test": "11429b0f5fdba1bde166559858b9080b51f9c2c04d0b04c95e7524f6797d4428",
    "holdout": "dd2c5f95762c4c598cfc4a63e5071465e148c90086d302f79f75b928f090ee33",
}
OUTPUT = Path("build/generalization")
TIMEOUT_MS = 10000
ROUNDS = 128
METHODS = ("M6.3", "spacer", "golem", "ice-dt")
COMMON = ("status", "reason", "elapsed_ms", "invariant", "rounds", "queries")


def settings(time_only=False):
    # Archived results remain auditable from a newer worktree. Live runs additionally
    # check the package loaded in this process before and after measurement.
    path = Path(__file__).resolve().parents[1] / "benchmarks/generalization/config.json"
    archived = json.loads(path.read_text(encoding="utf-8"))
    if archived["source_sha256"] != SOURCE_SHA256 or archived["commit"] != COMMIT:
        raise ValueError("archive differs from m6.3-frozen")
    for split, sha in MANIFESTS.items():
        if m41.digest(suites.ROOT / f"{split}.json") != sha:
            raise ValueError(f"changed frozen manifest: {split}")
    config = m63.experiment("dev")
    if (config["timeout_ms"], config["max_rounds"]) != (TIMEOUT_MS, ROUNDS):
        raise ValueError("M6.3 budget mismatch")
    config.update(suite="generalization", commit=COMMIT, source_sha256=SOURCE_SHA256,
                  revision=suites.REVISION, manifests=MANIFESTS, coefficients=suites.COEFFICIENTS,
                  profiles={
                      "M6.3": config["profiles"]["M6.3"],
                      "spacer": dict(engine="z3.Fixedpoint/spacer"),
                      "golem": dict(version=golem.VERSION, binary_sha256=golem.EXECUTABLE_SHA256,
                                    engine="spacer", logic="QF_LIA", validate=True),
                      "ice-dt": dict(algorithm="ICE-DT-penalty", max_rounds=ROUNDS,
                                     teacher_bounds=[2, 5, 10, None]),
                  })
    if time_only:
        config.update(suite="ice-dt-time-only",
                      profiles={"ice-dt": dict(config["profiles"]["ice-dt"], max_rounds=None)})
        config.pop("max_rounds")
    return config


def cases():
    reserved = {"extended-test": {i for f in suites.HELD_FAMILIES for i in suites.EXTENDED[f]},
                "holdout": set(suites.HOLDOUT)}
    for split in suites.FINAL:
        path = suites.ROOT / f"{split}.json"
        coefficients, items = read_manifest(path)
        if (coefficients != suites.COEFFICIENTS
                or {i["name"] for i in items} != {f"code2inv_{n}" for n in reserved[split]}):
            raise ValueError("unexpected reserved IDs or shears")
        for item in items:
            if "original_only" in item or item["expected"] != "unclassified":
                raise ValueError("unexpected original-only or classified test")
            yield split, item


def inputs():
    items, checks = [], []
    for split, case in cases():
        name = case["name"]
        items.append(m41.Input(split, name, "", case["expected"], case["spec"]))
        for k in suites.COEFFICIENTS:
            shear = Shear(case["target"], case["source"], k, case["new_name"])
            pair = generate_verified(case["spec"], shear)
            items.append(m41.Input(split, name, str(k), case["expected"], pair.spec, len(pair.checks)))
            checks.append(dict(split=split, case=name, coefficient=k, checks=pair.checks))
    return items, checks


def evaluate(task, *, time_only=False):
    item, method = task
    if method == "M6.3":
        result = m63.evaluate(task)
    else:
        loop = parse_loop(item.spec)
        k = int(item.coefficient) if item.coefficient else None
        if method == "spacer":
            result = asdict(spacer.check_safety(loop, TIMEOUT_MS))
        elif method == "golem":
            result = asdict(golem.solve(loop, golem.BINARY, item.name, k, TIMEOUT_MS))
        elif method == "ice-dt":
            result = asdict(ice_dt.solve(loop, item.name, k, TIMEOUT_MS, None if time_only else ROUNDS))
        else:
            raise ValueError(method)
    row = dict(split=item.split, case=item.name, coefficient=item.coefficient,
               expected=item.expected, profile=method)
    row.update({k: result.get(k, "") for k in COMMON})
    row["elapsed_ms"] = round(row["elapsed_ms"], 3)
    # Retain the full learner diagnostics for the existing certificate auditor.
    extra = {k: v for k, v in result.items() if k not in row and k != "method" and v is not None}
    row["details"] = json.dumps(extra, separators=(",", ":"))
    return row


def run(out, workers, time_only=False):
    if fingerprint(Path(m63.__file__).parent) != SOURCE_SHA256:
        raise ValueError("load m6.3-frozen using python -m evaluation.replay")
    config = settings(time_only)
    if time_only:
        out = out / "ice-dt-time-only"
    else:
        golem.check_binary(golem.BINARY)
    items, checks = inputs()
    suites.dump(out / "equivalence.json", checks)
    config["equivalence_sha256"] = m41.digest(out / "equivalence.json")
    m41.run_profiles(out, workers, config, partial(evaluate, time_only=time_only), inputs=items)
    if fingerprint(Path(m63.__file__).parent) != config["source_sha256"]:
        raise ValueError("source changed during measurement")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", type=Path, default=OUTPUT)
    parser.add_argument("--workers", type=int, default=8)
    parser.add_argument("--time-only", action="store_true", help="rerun ICE-DT without the round cap")
    args = parser.parse_args()
    run(args.output_dir, args.workers, args.time_only)


if __name__ == "__main__":
    main()
