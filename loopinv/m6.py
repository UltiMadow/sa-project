"""Paired comparison of sparse affine equalities and branch-local auxiliaries."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from . import affine, m5, m41, m42, m42bc, m43, m44

OUTPUT = Path("build/m6")
PROFILES = {"both-fresh": "off", "gcd-phase": "off", "M6.1": "directions",
            "M6.2": "branches", "M6": "both"}
REPEATS = {**m5.REPEATS, "scale-serial": "scale"}
SUITES = ("dev", "modular", "scale", *REPEATS)


def experiment(suite, root):
    source = REPEATS.get(suite, suite)
    config, _ = m5.experiment("dev" if source == "scale" else source, root, conditional=True)
    if source == "scale":
        scale, _ = m44.experiment("scale", root)
        for key in ("scaling", "manifests", "selector_max_disjunctions", "fixed_sample_replay"):
            config[key] = scale[key]
    config.update(suite=source, affine_window=affine.WINDOW, min_steps=affine.MIN_STEPS,
                  max_affine_rounds=affine.MAX_ROUNDS, max_supports=affine.MAX_SUPPORTS,
                  max_branches=affine.MAX_BRANCHES, max_atoms=affine.MAX_ATOMS)
    profiles = config["profiles"]
    config["profiles"] = {p: dict(profiles[p if p in profiles else "gcd-phase"], affine=mode)
                          for p, mode in PROFILES.items()}
    return m42.select_changes(config, root / source if suite in REPEATS else None)


def inputs(source):
    if source == "modular":
        return m5.synthetic_inputs()
    if source == "scale":
        return m42bc.scale_inputs()
    return None


def evaluate(task):
    item, profile = task
    row, stats = m42bc.measure(item, profile, *m42bc.PROFILES[m43.BASE], stage_policy="adaptive",
                               property_candidates="both-fresh", affine=PROFILES[profile],
                               modular="off" if profile == "both-fresh" else "gcd-phase")
    row.setdefault("properties", "{}")
    for key in ("routing", "modular", "affine"):
        row[key] = json.dumps(stats.get(key, {}), separators=(",", ":"))
    return row


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", type=Path, default=OUTPUT)
    parser.add_argument("--workers", type=int, default=8)
    parser.add_argument("--suite", choices=SUITES, default="dev")
    args = parser.parse_args()
    config, selected = experiment(args.suite, args.output_dir)
    if selected == set():
        parser.exit(0, "No disagreements to rerun.\n")
    m41.run_profiles(args.output_dir / args.suite, 1 if args.suite in REPEATS else args.workers,
                     config, evaluate, selected=selected, inputs=inputs(config["suite"]))
