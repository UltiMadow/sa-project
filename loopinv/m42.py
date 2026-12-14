"""M4.2-A development evaluation with and without M4.1 checkpoints."""

from __future__ import annotations

import argparse
import csv
import json
from collections import defaultdict
from pathlib import Path

from . import m41
from .strengthen import MAX_EXTRA_ROUNDS, MAX_PER_ATTEMPT

OUTPUT = Path("build/m42")
# M4.1's extended policy keeps all remaining global time after the second gate.
PROFILES = {"full": ("full", False), "staged": ("staged", False),
            "full+A": ("full", True), "staged+A": ("staged", True)}
PER_FIT = "staged+A-once"
FOLLOWUP = ("staged", "staged+A", PER_FIT)


def settings(followup: bool = False) -> dict:
    config = m41.settings(m41.TIMEOUT_MS)
    config["profiles"] = {name: {"limits": config["profiles"][policy], "strengthen": active}
                          for name, (policy, active) in PROFILES.items()}
    config.update(max_per_attempt=MAX_PER_ATTEMPT, max_extra_rounds=MAX_EXTRA_ROUNDS)
    if followup:
        profiles = config["profiles"]
        profiles[PER_FIT] = dict(profiles["staged+A"], progress_per_fit=True)
        config["profiles"] = {name: profiles[name] for name in FOLLOWUP}
    return config


def evaluate(task: tuple[m41.Input, str]) -> dict:
    item, profile = task
    policy, active = PROFILES["staged+A" if profile == PER_FIT else profile]
    row, result = m41.measure(item, profile, m41.policies(m41.TIMEOUT_MS)[policy],
                              strengthen=active, progress_per_fit=profile == PER_FIT)
    linear = result.linear or {}
    for key in ("attempts", "extra_rounds", "exhausted", "capped"):
        row[key] = linear.get(key, 0)
    row["strengthened_from"] = linear.get("strengthened_from", "")
    for phase, count in result.queries.items():
        row[f"{phase}_queries"] = count
    return row


def experiment(changes_from: Path | None = None, followup: bool = False) -> tuple[dict, set | None]:
    """For a serial sensitivity check, keep every input on which any profiles disagreed."""
    return select_changes(settings(followup), changes_from)


def select_changes(config: dict, changes_from: Path | None) -> tuple[dict, set | None]:
    if changes_from is None:
        return config, None
    source = json.loads((changes_from / "config.json").read_text(encoding="utf-8"))
    path = changes_from / "results.csv"
    if (any(source[k] != v for k, v in config.items()) or source["csv_sha256"] != m41.digest(path)):
        raise ValueError("source experiment mismatch")
    statuses = defaultdict(set)
    with path.open(encoding="utf-8", newline="") as file:
        for row in csv.DictReader(file):
            statuses[row["split"], row["case"], row["coefficient"]].add(row["status"])
    config["changes_from_sha256"] = source["csv_sha256"]
    return config, {k for k, values in statuses.items() if len(values) > 1}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", type=Path, default=OUTPUT)
    parser.add_argument("--workers", type=int, default=8)
    parser.add_argument("--changes-from", type=Path, help="rerun only disagreements from a full trial")
    parser.add_argument("--followup", action="store_true", help="compare staged progress accounting")
    args = parser.parse_args()
    config, selected = experiment(args.changes_from, args.followup)
    if selected == set():
        parser.exit(0, "No disagreements to rerun.\n")
    if args.changes_from and args.output_dir.resolve() == args.changes_from.resolve():
        parser.error("select a different output directory for the repeat")
    m41.run_profiles(args.output_dir, args.workers, config, evaluate, selected=selected)
