"""Compare branch-conditional equalities to M6 and the both-fresh control."""

from __future__ import annotations

import argparse
import json
from dataclasses import replace
from pathlib import Path

from . import m6, m41, m42bc, m43, phase_equalities

OUTPUT = Path("build/m63")
REPEATS = 5
STABILITY = ("serial", "parallel")
SUITES = ("dev", "modular", "scale", *STABILITY)
# Fixed from the previous M6 study. These identifiers only select evaluation tasks.
MISSED = (("lam4inv_176", "3"), ("lam4inv_181", "-3"), ("lam4inv_181", "-1"))
SENSITIVE = (("lam4inv_244", ""), ("lam4inv_244", "-3"), ("lam4inv_245", "3"))


def experiment(suite):
    repeat = suite in STABILITY
    config, _ = m6.experiment("dev" if repeat else suite, OUTPUT)
    controls = ("M6", "M6.3") if repeat else ("both-fresh", "M6", "M6.3")
    profiles = {p: dict(config["profiles"]["M6" if p == "M6.3" else p], phase_equalities=p == "M6.3")
                for p in controls}
    config.update(profiles=profiles, suite=suite, regional_arms=phase_equalities.MAX_ARMS,
                  regional_directions=phase_equalities.MAX_DIRECTIONS, regional_rounds=phase_equalities.MAX_ROUNDS)
    if repeat:
        config.update(repetitions=REPEATS, targets=[list(k) for k in MISSED + SENSITIVE],
                      include_family_controls=suite == "parallel")
    return config


def repeated_inputs(suite):
    targets = MISSED + SENSITIVE
    families = {name for name, _ in targets}
    items = [i for i in m41.development_inputs() if i.split == "b2-dev" and i.name in families
             and (suite == "parallel" or (i.name, i.coefficient) in targets)]
    if len(items) != (5 * len(families) if suite == "parallel" else len(targets)):
        raise ValueError("incomplete stability cohort")
    # Rotate the input order as well as the profile order in run_profiles.
    for index in range(REPEATS):
        for item in items[index:] + items[:index]:
            yield replace(item, split=f"run-{index+1}")


def inputs(suite):
    return repeated_inputs(suite) if suite in STABILITY else m6.inputs(suite)


def evaluate(task):
    item, profile = task
    if profile != "M6.3":
        row = m6.evaluate(task)
        row["phase_equalities"] = "{}"
        return row
    row, stats = m42bc.measure(item, profile, *m42bc.PROFILES[m43.BASE], stage_policy="adaptive",
                               property_candidates="both-fresh", affine="both", modular="gcd-phase",
                               phase_equalities=True)
    row.setdefault("properties", "{}")
    for key in ("routing", "modular", "affine", "phase_equalities"):
        row[key] = json.dumps(stats.get(key, {}), separators=(",", ":"))
    return row


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", type=Path, default=OUTPUT)
    parser.add_argument("--workers", type=int, default=8)
    parser.add_argument("--suite", choices=SUITES, default="dev")
    args = parser.parse_args()
    workers = 1 if args.suite == "serial" else args.workers
    if args.suite == "parallel" and workers < 2:
        parser.error("parallel stability evaluation requires at least two workers")
    m41.run_profiles(args.output_dir / args.suite, workers, experiment(args.suite), evaluate,
                     inputs=inputs(args.suite))
