"""Isolate the two routing decisions on the frozen M4.2-B/C workloads."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from . import m41, m42, m42bc, routing

OUTPUT = Path("build/m43")
BASE = "ABC+offset"
SUITES = ("dev", "scale", "serial", "scale-serial")
REPEATS = {"serial": "dev", "scale-serial": "scale"}


def experiment(suite: str, root: Path) -> tuple[dict, set | None]:
    config = m42bc.settings(suite in ("scale", "scale-serial"))
    base = config["profiles"][BASE]
    config.update(profiles={k: dict(base, stage_policy=k) for k in routing.POLICIES},
                  window=routing.WINDOW, trigger=routing.TRIGGER, probe_rounds=routing.PROBE_ROUNDS,
                  probe_pairs=routing.PROBE_PAIRS, mask_pairs=routing.MASK_PAIRS)
    return m42.select_changes(config, root / REPEATS[suite] if suite in REPEATS else None)


def evaluate(task: tuple[m41.Input, str]) -> dict:
    item, policy = task
    row, stats = m42bc.measure(item, policy, *m42bc.PROFILES[BASE], stage_policy=policy)
    row["routing"] = json.dumps(stats.get("routing", {}), separators=(",", ":"))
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
                     config, evaluate, selected=selected,
                     inputs=m42bc.scale_inputs() if config["scaling"] else None)
