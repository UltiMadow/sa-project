"""Paired whole-property probes on the M4.3 development and scaling inputs."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from . import m41, m42, m42bc, m43

OUTPUT = Path("build/m44")
PROFILES = {"M4.3": "off", "Q": "post", "both-fresh": "both-fresh", "M4.4": "both"}
FOLLOWUP = {"M4.3": "off", "both-fresh": "both-fresh", "selective": "selective"}


def experiment(suite: str, root: Path, followup: bool = False) -> tuple[dict, set | None]:
    source = m43.REPEATS.get(suite, suite)
    config, _ = m43.experiment(source, root)
    base = config["profiles"]["adaptive"]
    profiles = FOLLOWUP if followup else PROFILES
    config["profiles"] = {name: dict(base, property_candidates=mode) for name, mode in profiles.items()}
    config["fixed_sample_replay"] = "selection only"
    return m42.select_changes(config, root / source if source != suite else None)


def evaluate(task: tuple[m41.Input, str]) -> dict:
    item, name = task
    row, stats = m42bc.measure(item, name, *m42bc.PROFILES[m43.BASE], stage_policy="adaptive",
                               property_candidates=(PROFILES | FOLLOWUP)[name])
    # Fixed-sample replay is a selection microbenchmark without verification or probes.
    props = row.pop("properties", "{}")
    row["routing"] = json.dumps(stats.get("routing", {}), separators=(",", ":"))
    row["properties"] = props
    return row


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", type=Path, default=OUTPUT)
    parser.add_argument("--workers", type=int, default=8)
    parser.add_argument("--suite", choices=m43.SUITES, default="dev")
    parser.add_argument("--followup", action="store_true", help="measure selective feedback separately")
    args = parser.parse_args()
    if args.followup:
        args.output_dir /= "followup"
    config, selected = experiment(args.suite, args.output_dir, args.followup)
    if selected == set():
        parser.exit(0, "No disagreements to rerun.\n")
    m41.run_profiles(args.output_dir / args.suite, 1 if args.suite in m43.REPEATS else args.workers,
                     config, evaluate, selected=selected,
                     inputs=m42bc.scale_inputs() if config["scaling"] else None)
