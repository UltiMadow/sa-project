"""Paired template search ablations on development inputs and scalability controls."""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
from time import monotonic

from . import m41, m42, scale
from .challenge import counted
from .ice import SearchStopped
from .linear import DEFAULT_BOUND, DEFAULT_SLOTS
from .model import ExpressionParser, parse_loop
from .routing import StageRouter
from .stages import LinearBudget
from .strengthen import StrengtheningSearch
from .synthesis import syntax_atoms
from .templates import MAX_TRIALS, MAX_VARIABLES, TRIAL_MS, TemplateGuide

OUTPUT = Path("build/m42bc")
PROFILES = {"A": ("plain", False), "AB": ("sparse", False), "AC": ("directions", False),
            "ABC": ("both", False), "A+offset": ("plain", True), "ABC+offset": ("both", True)}
LIMITS = m41.policies(m41.TIMEOUT_MS)["staged"]
COUNTERS = ("template_trials", "template_hits", "template_timeouts", "template_fallbacks",
            "sparse_trials", "direction_trials", "branch_trials", "offset_origins", "template_ms")
DIMENSIONS = (3, 4, 5, 6, 8, 10)
SLOPES = (2, 3, 4, 5, 7)


def noise_spec(width: int, slope: int) -> dict:
    # Insert unchanged initialized variables before the target to avoid a prefix advantage.
    padding = [f"z{i}" for i in range(width - 3)]
    return counted([*padding, "y"], [{"y": f"y + {slope}"}, {"y": f"y + {slope+1}"}],
                   f"y >= {slope}*n")


def scale_inputs():
    for width in scale.WIDTHS:
        for k in scale.LEVELS:
            spec = scale.scale_spec(width, k)
            for stage in ("replay", "full"):
                yield m41.Input(stage, str(width), str(k), "valid", spec)
    for width in DIMENSIONS:
        for slope in SLOPES:
            yield m41.Input("variables", str(width), str(slope), "valid", noise_spec(width, slope))


def settings(scaling: bool) -> dict:
    config = m42.settings()
    config.update(profiles={p: dict(templates=mode, derived_offsets=offsets)
                            for p, (mode, offsets) in PROFILES.items()},
                  limits_ms=list(LIMITS), progress_per_fit=True, strengthen=True,
                  template_trials=MAX_TRIALS, trial_ms=TRIAL_MS, max_variables=MAX_VARIABLES,
                  scaling=scaling)
    if scaling:
        data = [(i.split, i.name, i.coefficient, i.spec) for i in scale_inputs()]
        config["manifests"] = {"scale": hashlib.sha256(json.dumps(data, sort_keys=True).encode()).hexdigest()}
        config["selector_max_disjunctions"] = 4
    return config


def replay(item, profile: str, mode: str, offsets: bool, stage_policy: str = "sequential") -> tuple:
    """Original fixed ICE workload, with the same four-clause allowance as scale.worker."""
    loop = parse_loop(item.spec)
    budget = LinearBudget(m41.TIMEOUT_MS, LIMITS)
    parser = ExpressionParser(loop.names)
    entry = syntax_atoms(parser, [loop.syntax.entry], budget)
    post = syntax_atoms(parser, [loop.syntax.exit], budget)
    if len(entry) != int(item.name) or len(post) != int(item.name) or set(entry) & set(post):
        raise ValueError("unexpected scale dimensions")
    guide = TemplateGuide(mode, offsets) if mode != "plain" or offsets else None
    learner = StrengtheningSearch(list(entry + post), entry, post, 4, loop, DEFAULT_SLOTS,
                                  DEFAULT_BOUND, guide,
                                  StageRouter(stage_policy) if stage_policy != "sequential" else None)
    candidate, status, reason = None, "UNKNOWN", ""
    try:
        for sample in scale.examples(int(item.coefficient)):
            budget.remaining_ms()
            learner.refine(sample)
        candidate = learner.select(budget)
        budget.remaining_ms()
        if candidate is not None:
            status = "CONSISTENT"
    except SearchStopped as exc:
        reason = str(exc)
    elapsed = (monotonic() - budget.started) * 1000
    formula = ""
    if status == "CONSISTENT":
        formula = " and ".join(p.display(loop.names) for p in candidate) or "True"
    return dict(split=item.split, case=item.name, coefficient=item.coefficient, expected=item.expected,
                profile=profile, status=status, reason=reason, elapsed_ms=round(elapsed, 3),
                rounds=0, queries=sum(budget.queries.values()), selection_ms="", linear_queries=0,
                linear_ms=0, linear_slots=0, linear_rounds=0, learned="", invariant=formula,
                stop="", feedback=0, inductive=0, decisions="[]"), learner.linear_statistics(budget), budget.queries


def evaluate(task: tuple[m41.Input, str]) -> dict:
    item, profile = task
    mode, offsets = PROFILES[profile]
    return measure(item, profile, mode, offsets)[0]


def measure(item: m41.Input, profile: str, mode: str, offsets: bool,
            stage_policy: str = "sequential", property_candidates: str = "off",
            modular: str = "off", affine: str = "off", phase_equalities: bool = False) -> tuple[dict, dict]:
    if item.split == "replay":
        row, stats, queries = replay(item, profile, mode, offsets, stage_policy)
    else:
        row, result = m41.measure(item, profile, LIMITS, strengthen=True, progress_per_fit=True,
                                  linear_templates=mode, derived_offsets=offsets,
                                  stage_policy=stage_policy, property_candidates=property_candidates, modular=modular,
                                  affine=affine, phase_equalities=phase_equalities,
                                  max_disjunctions=4 if item.split == "full" else m41.CLAUSES)
        stats, queries = result.linear or {}, result.queries
        if result.properties is not None:
            row["properties"] = json.dumps(result.properties, separators=(",", ":"))
    for key in ("attempts", "extra_rounds", "exhausted", "capped", *COUNTERS):
        row[key] = stats.get(key, 0)
    row["strengthened_from"] = stats.get("strengthened_from", "")
    for phase, count in queries.items():
        row[f"{phase}_queries"] = count
    for key in ("supports", "directions"):
        row[key] = json.dumps(stats.get(key, []), separators=(",", ":"))
    return row, stats


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", type=Path, default=OUTPUT)
    parser.add_argument("--workers", type=int, default=8)
    parser.add_argument("--scale", action="store_true")
    args = parser.parse_args()
    m41.run_profiles(args.output_dir / ("scale" if args.scale else "dev"), args.workers,
                     settings(args.scale), evaluate, inputs=scale_inputs() if args.scale else None)
