"""Freeze the Code2Inv splits using import checks, without inferring invariants."""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path

import z3

from .c_loop import UnsupportedLoop
from .code2inv import SOURCE, choose_shear, import_loop, revision
from .model import parse_loop

ROOT = Path(__file__).resolve().parents[1] / "benchmarks" / "b1"
CORE = (1, 2, 3, 4, 5, 23, 24, 26, 27, 106, 107, 108)
HOLDOUT = (28, 29, 63, 64, 65, 66, 67, 68, 70, 83, 84, 85, 91, 94, 95, 96, 97,
           98, 99, 100, 101, 102, 109, 110, 111, 118, 119, 120, 121, 128, 130, 131, 133)
# Freeze whole families before measuring any of the newly supported cases.
EXTENDED = {
    "paired-increment": (7, 9),
    "last-index": (15, 16, 17, 18),
    "unit-counter": (25, 30, 103),
    "reset": (35, 36, 37, 38, 40, 41, 42, 43, 45, 46, 47, 48, 50, 51, 52, 56, 61),
    "offset": (71, 72, 73),
    "ordered-bounds": (77, 78, 79),
    "lock": (87, 88),
    "sum": (93,),
    "paired-sum": (114,),
    "paired-decrement": (124,),
    "digit": (132,),
}
HELD_FAMILIES = {"last-index", "offset", "lock"}
DEV = ("core", "extended-dev", "challenge")
FINAL = ("extended-test", "holdout")
REVISION = "336a7063ae0d6313a6993dfb897766d01d5ba41a"
COEFFICIENTS = [-3, -1, 1, 3]
LAM4INV_DEV = "LaM4Inv（开发子集）"


def suite_label(split: str) -> str:
    """Keep archived manifest keys and the original --single B2 CLI compatible."""
    return LAM4INV_DEV if split in ("B2", "b2-dev") else split


def dump(path: Path, obj) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def case_for(name: str, spec: dict, expected: str = "unclassified") -> dict:
    loop = parse_loop(spec)
    case = {"name": name, "expected": expected, "spec": spec}
    try:
        target, source, fresh = choose_shear(loop, spec, allow_fallback=True)
        case.update(target=target, source=source, new_name=fresh)
    except UnsupportedLoop as exc:
        case["original_only"] = str(exc)
    return case


def scan(source: Path) -> tuple[dict[int, dict], list[dict]]:
    if revision(source) != REVISION:
        raise ValueError("Code2Inv revision does not match the frozen suite")
    base = source / SOURCE
    cases, ledger, seen = {}, [], {}
    for number in range(1, 134):
        src = (base / "c" / f"{number}.c").read_bytes()
        vc = (base / "c_smt2" / f"{number}.c.smt").read_bytes()
        row = {"id": number, "source_sha256": hashlib.sha256(src).hexdigest(),
               "vc_sha256": hashlib.sha256(vc).hexdigest()}
        ledger.append(row)
        try:
            spec, loop, checks = import_loop(src.decode(), vc.decode())
        except (ValueError, z3.Z3Exception) as exc:
            row.update(split="unsupported", reason=str(exc).splitlines()[0])
            continue
        row["checks"] = checks
        signature = json.dumps(spec, sort_keys=True)
        if signature in seen:
            row.update(split="duplicate", duplicate_of=seen[signature])
            continue
        seen[signature] = number
        if number in CORE or number in HOLDOUT:
            row["split"] = "core" if number in CORE else "holdout"
        else:
            # Entries 44 and 115 reorder conjuncts of earlier assertions. Check
            # the equivalence instead of trusting their numbering.
            if number in (44, 115):
                prior = cases[number - 1]["spec"]
                solver = z3.Solver()
                solver.add(z3.Xor(loop.postcondition, parse_loop(prior).postcondition))
                if dict(spec, post=prior["post"]) != prior or solver.check() != z3.unsat:
                    raise ValueError(f"unexpected change to duplicate {number}")
                row.update(split="duplicate", duplicate_of=number - 1, post_xor="unsat")
                continue
            if z3.is_true(z3.simplify(loop.postcondition)):
                row.update(split="trivial", reason="postcondition simplifies to True")
                continue
            family = next((key for key, ids in EXTENDED.items() if number in ids), None)
            if family is None:
                raise ValueError(f"unexpected new case {number}, review the frozen split")
            row.update(family=family, split="extended-test" if family in HELD_FAMILIES else "extended-dev")
        cases[number] = case_for(f"code2inv_{number}", spec)
    return cases, ledger


def prepare_public(source: Path, output: Path) -> None:
    cases, ledger = scan(source)
    expected = set(CORE + HOLDOUT).union(*EXTENDED.values())
    if set(cases) != expected:
        raise ValueError(f"unexpected change in eligible IDs {set(cases) ^ expected}")
    core_scan = json.loads((ROOT.parent / "code2inv/selection.json").read_text(encoding="utf-8"))
    for row in core_scan["scan"]:
        if row["status"] == "selected":
            cases[row["id"]]["expected"] = row["expected"]
    for split in ("core", "extended-dev", *FINAL):
        selected = [cases[row["id"]] for row in ledger if row["split"] == split]
        dump(output / f"{split}.json", {"split": split, "revision": REVISION,
                                        "coefficients": COEFFICIENTS, "cases": selected})
        print(split, len(selected), flush=True)
    dump(output / "selection.json", {"revision": REVISION, "scan": ledger})


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, default=Path("build/b1/suites"))
    args = parser.parse_args()
    prepare_public(args.source, args.output_dir)


if __name__ == "__main__":
    main()
