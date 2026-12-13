"""Recreate B1 inputs, recheck serialized ICE proofs and audit the disjunction cap."""

from __future__ import annotations

import argparse
import csv
from collections import Counter
from pathlib import Path

from .benchmark import read_manifest
from .challenge import verify_proof, witness
from .model import parse_loop
from .shear import Shear, generate_verified
from .spacer_benchmark import METHODS
from .suites import DEV, ROOT, dump
from .synthesis import synthesize


def key(row: dict) -> tuple[str, str, str]:
    return row["case"], row["coefficient"], row["method"]


def load_rows(path: Path) -> dict:
    with path.open(encoding="utf-8", newline="") as file:
        rows = list(csv.DictReader(file))
    results = {key(r): r for r in rows}
    if len(rows) != len(results):
        raise ValueError(f"duplicate results in {path}")
    return results


def audit(directory: Path, split: str) -> dict:
    rows = load_rows(directory / split / "results.csv")
    # The pre-M3.3 archive has the original eight methods and no linear columns.
    methods = METHODS if "linear_slots" in next(iter(rows.values())) else tuple(
        m for m in METHODS if m != "adaptive-linear")
    coefficients, cases = read_manifest(ROOT / f"{split}.json")
    counts = Counter()
    levels = {}
    errors = {}
    previous = load_rows(ROOT.parent / "code2inv/m3_results.csv") if split == "core" else {}
    changed = []
    for case in cases:
        name = case["name"]
        original = parse_loop(case["spec"])
        inputs = {"": original}
        if "original_only" not in case:
            for k in coefficients:
                pair = generate_verified(case["spec"], Shear(case["target"], case["source"],
                                                             k, case["new_name"]))
                counts["equivalence_queries"] += len(pair.checks)
                inputs[str(k)] = pair.variant
        statuses = set()
        for coefficient, loop in inputs.items():
            counts["inputs"] += 1
            for method in methods:
                identifier = name, coefficient, method
                row = rows.pop(identifier)
                counts["runs"] += 1
                statuses.add(row["status"])
                if identifier in previous and row["status"] != previous[identifier]["status"]:
                    changed.append(identifier)
                if row["status"] == "PROVED" and method != "spacer":
                    counts["proof_queries"] += len(verify_proof(loop, row["invariant"]))
                    counts["ice_proofs"] += 1
            if name == "disj_4":
                result = synthesize(loop, mode="adaptive", max_disjunctions=4)
                detail = {"status": result.status, "expansions": result.adaptive["expansions"]}
                if result.invariant is not None:
                    detail["invariant"] = " and ".join(p.display(loop.names) for p in result.invariant)
                    detail["checks"] = verify_proof(loop, detail["invariant"])
                levels[coefficient or "original"] = detail
        if ("PROVED" in statuses and ("VIOLATED" in statuses or case["expected"] == "invalid")
                or "VIOLATED" in statuses and case["expected"] == "valid"):
            raise ValueError(f"contradictory results for {name}")
        if name == "code2inv_61" and "VIOLATED" in statuses:
            errors[name] = witness(original, 1, error=True)
    if rows:
        raise ValueError("unexpected additional records")
    return dict(counts, core_status_changes=changed, adaptive_cap_4=levels, error_traces=errors)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--results", type=Path, default=Path("build/b1"))
    parser.add_argument("--output", type=Path, default=Path("build/b1/audit.json"))
    args = parser.parse_args()
    report = {split: audit(args.results, split) for split in DEV}
    dump(args.output, report)
    print(args.output)
