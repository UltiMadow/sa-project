"""Matched modular evaluations with a fresh M4.4 both-fresh control."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from . import m41, m42, m42bc, m43, m44, modular, phase

OUTPUT = Path("build/m5")
MANIFEST = Path(__file__).resolve().parents[1] / "benchmarks/m5/synthetic-modular.json"
PROFILES = {"both-fresh": "off", "parity": "parity", "gcd": "gcd"}
FOLLOWUP = {"both-fresh": "off", "gcd": "gcd", "gcd-screened": "gcd-screened"}
PHASE = {"both-fresh": "off", "gcd": "gcd", "gcd-phase": "gcd-phase"}
ALL_PROFILES = PROFILES | FOLLOWUP | PHASE
REPEATS = {"serial": "dev", "modular-serial": "modular"}
SUITES = ("dev", "modular", *REPEATS)


def synthetic_inputs():
    for item in json.loads(MANIFEST.read_text(encoding="utf-8"))["cases"]:
        yield m41.Input(item["family"], item["name"], "", item["expected"], item["spec"])


def experiment(suite: str, root: Path, followup: bool = False, conditional: bool = False):
    source = REPEATS.get(suite, suite)
    config, _ = m44.experiment("dev", root)
    config.pop("fixed_sample_replay")
    base = config["profiles"]["both-fresh"]
    modes = PHASE if conditional else FOLLOWUP if followup else PROFILES
    if conditional:
        config.update(max_regions=phase.MAX_REGIONS, max_conditional=phase.MAX_CONDITIONAL,
                      require_phase_motion=True, check_phase_history=True)
    config.update(profiles={name: dict(base, modular=mode) for name, mode in modes.items()},
                  max_modulus=modular.MAX_MODULUS, max_directions=modular.MAX_DIRECTIONS,
                  max_modular_atoms=modular.MAX_ATOMS, suite=source)
    if source == "modular":
        config["manifests"] = {"Synthetic-Modular": m41.digest(MANIFEST)}
    return m42.select_changes(config, root / source if source != suite else None)


def evaluate(task: tuple[m41.Input, str]) -> dict:
    item, name = task
    row, stats = m42bc.measure(item, name, *m42bc.PROFILES[m43.BASE], stage_policy="adaptive",
                               property_candidates="both-fresh", modular=ALL_PROFILES[name])
    row["routing"] = json.dumps(stats.get("routing", {}), separators=(",", ":"))
    row["modular"] = json.dumps(stats.get("modular", {}), separators=(",", ":"))
    return row


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", type=Path, default=OUTPUT)
    parser.add_argument("--workers", type=int, default=8)
    parser.add_argument("--suite", choices=SUITES, default="dev")
    trial = parser.add_mutually_exclusive_group()
    trial.add_argument("--followup", action="store_true", help="measure candidate screening separately")
    trial.add_argument("--phase", action="store_true", help="compare global and conditional congruences")
    args = parser.parse_args()
    if args.followup or args.phase:
        args.output_dir /= "phase" if args.phase else "followup"
    config, selected = experiment(args.suite, args.output_dir, args.followup, args.phase)
    if selected == set():
        parser.exit(0, "No disagreements to rerun.\n")
    m41.run_profiles(args.output_dir / args.suite, 1 if args.suite in REPEATS else args.workers,
                     config, evaluate, selected=selected,
                     inputs=synthetic_inputs() if config["suite"] == "modular" else None)
