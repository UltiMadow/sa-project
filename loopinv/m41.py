"""Run M4.1 and two controls on the frozen development inputs only."""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import platform
from dataclasses import dataclass
from functools import partial
from multiprocessing import get_context
from pathlib import Path

import z3

from .benchmark import read_manifest
from .lam4inv import B2
from .linear import DEFAULT_BOUND, DEFAULT_SLOTS
from .model import parse_loop
from .shear import Shear, generate_verified
from .stages import MIN_FEEDBACK, PROFILES
from .suites import DEV, ROOT, dump
from .synthesis import Result, synthesize

OUTPUT = Path("build/m41")
MANIFESTS = {s: ROOT / f"{s}.json" for s in DEV} | {"b2-dev": B2 / "b2-dev.json"}
TIMEOUT_MS = 10000
MAX_ROUNDS = 128
CLAUSES = 3


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


@dataclass
class Input:
    split: str
    name: str
    coefficient: str
    expected: str
    spec: dict
    equivalence_checks: int = 0


def development_inputs():
    for split, manifest in MANIFESTS.items():
        coefficients, cases = read_manifest(manifest)
        for case in cases:
            name, expected = case["name"], case["expected"]
            yield Input(split, name, "", expected, case["spec"])
            if "original_only" not in case:
                for k in coefficients:
                    shear = Shear(case["target"], case["source"], k, case["new_name"])
                    variant = generate_verified(case["spec"], shear)
                    yield Input(split, name, str(k), expected, variant.spec, len(variant.checks))


def policies(final_ms: int) -> dict:
    first, second, _ = PROFILES["staged"]
    if not second < final_ms <= TIMEOUT_MS:
        raise ValueError("final linear cap must exceed the second checkpoint and fit the global budget")
    return {**PROFILES, "staged": (first, second, final_ms)}


def settings(final_ms: int = PROFILES["staged"][-1]) -> dict:
    return dict(timeout_ms=TIMEOUT_MS, max_rounds=MAX_ROUNDS, max_disjunctions=CLAUSES,
                max_linear=DEFAULT_SLOTS, coefficient_bound=DEFAULT_BOUND,
                profiles={m: list(v) if v else None for m, v in policies(final_ms).items()},
                min_feedback=MIN_FEEDBACK, manifests={s: digest(p) for s, p in MANIFESTS.items()})


def evaluate(task: tuple[Input, str], *, final_ms: int = PROFILES["staged"][-1]) -> dict:
    item, profile = task
    row, _ = measure(item, profile, policies(final_ms)[profile])
    return row


def measure(item: Input, profile: str, limits: tuple[int, ...] | None, *,
            strengthen: bool = False, progress_per_fit: bool = False,
            linear_templates: str = "plain", derived_offsets: bool = False,
            max_disjunctions: int = CLAUSES, stage_policy: str = "sequential",
            property_candidates: str = "off", modular: str = "off",
            affine: str = "off", phase_equalities: bool = False) -> tuple[dict, Result]:
    loop = parse_loop(item.spec)
    r = synthesize(loop, mode="adaptive-linear", timeout_ms=TIMEOUT_MS, max_rounds=MAX_ROUNDS,
                   max_disjunctions=max_disjunctions, max_linear=DEFAULT_SLOTS, coefficient_bound=DEFAULT_BOUND,
                   linear_templates=linear_templates, derived_offsets=derived_offsets,
                   stage_policy=stage_policy, property_candidates=property_candidates, modular=modular, affine=affine,
                   phase_equalities=phase_equalities,
                   linear_limits_ms=limits, strengthen=strengthen, progress_per_fit=progress_per_fit)
    formula = "" if r.invariant is None else (" and ".join(c.display(loop.names) for c in r.invariant)
                                              or "True")
    linear = r.linear or {}
    schedule = r.schedule or {}
    row = dict(split=item.split, case=item.name, coefficient=item.coefficient, expected=item.expected,
                profile=profile, status=r.status, reason=r.reason, elapsed_ms=round(r.elapsed_ms, 3),
                rounds=r.rounds, queries=sum(r.queries.values()), selection_ms=round(r.selection_ms, 3),
                linear_queries=linear.get("linear_queries", 0), linear_ms=linear.get("linear_ms", 0),
                linear_slots=linear.get("linear_slots", 0), linear_rounds=linear.get("linear_rounds", 0),
                learned=linear.get("learned", ""), invariant=formula, stop=schedule.get("stop", ""),
                feedback=schedule.get("feedback"), inductive=schedule.get("inductive"),
                decisions=json.dumps(schedule.get("decisions", []), separators=(",", ":")))
    return row, r


def run(output: Path, workers: int, final_ms: int = PROFILES["staged"][-1]) -> None:
    run_profiles(output, workers, settings(final_ms), partial(evaluate, final_ms=final_ms))


def run_profiles(output: Path, workers: int, config: dict, worker, *, selected=None, inputs=None) -> None:
    if workers < 1:
        raise ValueError("workers must be positive")
    profiles = list(config["profiles"])
    items = [i for i in (development_inputs() if inputs is None else inputs)
             if selected is None or (i.split, i.name, i.coefficient) in selected]
    if not items or (selected is not None and len(items) != len(selected)):
        raise ValueError("empty or invalid development selection")
    # Rotate dispatch order to avoid always running the same profile first.
    tasks = [(item, profiles[(i+j) % len(profiles)]) for i, item in enumerate(items)
             for j in range(len(profiles))]
    output.mkdir(parents=True, exist_ok=True)
    temporary = output / "results.partial.csv"
    # Each measurement starts with a fresh solver context, including each shear.
    with temporary.open("w", encoding="utf-8", newline="") as file:
        with get_context("spawn").Pool(workers, maxtasksperchild=1) as pool:
            for i, row in enumerate(pool.imap(worker, tasks), 1):
                if i == 1:
                    writer = csv.DictWriter(file, fieldnames=list(row), lineterminator="\n")
                    writer.writeheader()
                writer.writerow(row)
                if i % 150 == 0 or i == len(tasks):
                    file.flush()
                    print(f"{i}/{len(tasks)} {row['split']} {row['case']}", flush=True)
    temporary.replace(output / "results.csv")
    dump(output / "config.json", dict(**config, python=platform.python_version(),
                                      z3=z3.get_version_string(), workers=workers,
                                      csv_sha256=digest(output / "results.csv")))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", type=Path, default=OUTPUT)
    parser.add_argument("--workers", type=int, default=8)
    parser.add_argument("--final-ms", type=int, default=PROFILES["staged"][-1],
                        help="cap after both staged checkpoints, measured from linear entry")
    args = parser.parse_args()
    run(args.output_dir, args.workers, args.final_ms)
