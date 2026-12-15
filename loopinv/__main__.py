"""Command-line entry point for invariant synthesis and proof export."""

import argparse
import json
from pathlib import Path

import z3

from .affine import MODES as AFFINE_MODES
from .model import load_loop
from .linear import DEFAULT_BOUND, DEFAULT_SLOTS
from .modular import MODES as MODULAR_MODES
from .properties import MODES as PROPERTY_MODES
from .routing import POLICIES
from .synthesis import MODES, SEARCHES, synthesize
from .stages import PROFILES
from .templates import MODES as TEMPLATE_MODES


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("loop", type=Path, help="loop specification in JSON")
    parser.add_argument("--mode", choices=MODES, default="guard")
    parser.add_argument("--search", choices=SEARCHES, default="ice")
    parser.add_argument("--max-rounds", type=int, default=128)
    parser.add_argument("--timeout-ms", type=int, default=10000)
    parser.add_argument("--max-disjunctions", type=int, default=3,
                        help="maximum symbolic clauses for adaptive ICE (default 3)")
    parser.add_argument("--max-linear", type=int, default=DEFAULT_SLOTS,
                        help="maximum number of fitted atoms for adaptive-linear")
    parser.add_argument("--coefficient-bound", type=int, default=DEFAULT_BOUND,
                        help="absolute bound on fitted coefficients and intercepts")
    parser.add_argument("--strengthen", action="store_true",
                        help="strengthen inductive adaptive-linear candidates with pool predicates")
    parser.add_argument("--progress-per-fit", action="store_true",
                        help="credit staged progress once per fit, including all its strengthenings")
    parser.add_argument("--linear-templates", choices=TEMPLATE_MODES, default="plain",
                        help="M4.2-B sparse support, M4.2-C sampled directions, or both")
    parser.add_argument("--derived-offsets", action="store_true",
                        help="also allow branch equation intercepts derived from sample origins")
    parser.add_argument("--stage-policy", choices=POLICIES, default="sequential",
                        help="M4.3 compact probes and/or certified skips before linear fitting")
    parser.add_argument("--property-candidates", choices=PROPERTY_MODES, default="off",
                        help="try Q or Q then (P or Q) before ICE, with full, fresh or selective feedback")
    parser.add_argument("--modular", choices=MODULAR_MODES, default="off",
                        help="add parity, global GCD or branch-conditional GCD predicates to adaptive-linear ICE")
    parser.add_argument("--affine", choices=AFFINE_MODES, default="off",
                        help="try sparse conserved directions and/or branch-local auxiliary bounds")
    parser.add_argument("--phase-equalities", action="store_true",
                        help="learn branch-conditional equalities from ICE positive examples")
    limits = parser.add_mutually_exclusive_group()
    limits.add_argument("--linear-budget", choices=PROFILES, default="full",
                        help="adaptive-linear profile: full (M3.3), fixed or staged (M4.1)")
    limits.add_argument("--linear-limits-ms", type=int, nargs="+",
                        help="one hard cap, or two checkpoints and a hard cap, in cumulative ms")
    parser.add_argument("--proof-dir", type=Path, help="export three SMT-LIB queries for a proof")
    args = parser.parse_args()

    try:
        loop = load_loop(args.loop)
        result = synthesize(loop, mode=args.mode, search=args.search,
                            max_rounds=args.max_rounds, timeout_ms=args.timeout_ms,
                            max_disjunctions=args.max_disjunctions, max_linear=args.max_linear,
                            coefficient_bound=args.coefficient_bound,
                            strengthen=args.strengthen, progress_per_fit=args.progress_per_fit,
                            linear_templates=args.linear_templates, derived_offsets=args.derived_offsets,
                            stage_policy=args.stage_policy,
                            property_candidates=args.property_candidates,
                            modular=args.modular, affine=args.affine, phase_equalities=args.phase_equalities,
                            linear_limits_ms=(tuple(args.linear_limits_ms) if args.linear_limits_ms
                                              else PROFILES[args.linear_budget]))
        proof_files = {}
        explanation = {}
        if args.proof_dir is not None and result.checks:
            args.proof_dir.mkdir(parents=True, exist_ok=True)
            for name, formula in result.checks.items():
                solver = z3.Solver()
                solver.add(formula)
                path = args.proof_dir / f"{name}.smt2"
                path.write_text(solver.to_smt2(), encoding="utf-8")
                proof_files[name] = str(path)
            trial = (result.linear or {}).get("affine", {})
            regional = (result.linear or {}).get("phase_equalities", {})
            if regional.get("sizes") and not regional["stop"]:
                trial = regional
            if trial.get("sizes") and not trial["stop"]:
                from .affine_proof import explain
                text = " and ".join(item.display(loop.names) for item in result.invariant)
                explanation = explain(loop, text, trial["evidence"])
    except (OSError, ValueError) as error:
        parser.exit(2, f"error: {error}\n")

    print(json.dumps({
        "status": result.status,
        "reason": result.reason,
        "mode": args.mode,
        "search": args.search,
        "invariant": (None if result.invariant is None else
                      [predicate.display(loop.names) for predicate in result.invariant]),
        "candidate_counts": result.candidate_counts,
        "rounds": result.rounds,
        "solver_queries": result.queries,
        "elapsed_ms": round(result.elapsed_ms, 2),
        "selection_ms": round(result.selection_ms, 2),
        **({"adaptive": result.adaptive} if result.adaptive is not None else {}),
        **({"linear": result.linear} if result.linear is not None else {}),
        **({"schedule": result.schedule} if result.schedule is not None else {}),
        **({"properties": result.properties} if result.properties is not None else {}),
        "proof_files": proof_files,
        **({"affine_explanation": explanation} if explanation else {}),
    }, ensure_ascii=False))


if __name__ == "__main__":
    main()
