"""Build B2 from the numbered LaM4Inv linear instances, without solving them."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
from collections import Counter, defaultdict
from itertools import permutations, product
from pathlib import Path

import z3

from .code2inv import CHECK_MS, import_loop, revision
from .model import Loop, parse_loop
from .suites import COEFFICIENTS, FINAL, ROOT, case_for, dump

REVISION = "a8898c609aed06da139d1a0797cc52c2d2f00d6d"
UPSTREAM = "https://github.com/SoftWiser-group/LaM4Inv"
DIRECTORY = Path("Benchmarks/Linear")
FLOAT_IDS = {240, 241, 242}
B2 = ROOT.parent / "b2"


def check(formula: z3.BoolRef) -> str:
    solver = z3.Solver()
    solver.set(timeout=CHECK_MS)
    solver.add(formula)
    result = solver.check()
    if result == z3.unknown:
        raise RuntimeError(f"selection inconclusive: {solver.reason_unknown()}")
    return str(result)


def relations(loop: Loop) -> tuple[z3.BoolRef, ...]:
    changed = z3.Or(*(x != y for x, y in zip(loop.state, loop.next_state)))
    return (loop.precondition, z3.And(changed, loop.guard, loop.transition),
            z3.And(loop.exit_condition, z3.Not(loop.postcondition)))


def bounds(formula: z3.BoolRef, term: z3.ArithRef) -> tuple[str, ...]:
    opt = z3.Optimize()
    opt.set(timeout=CHECK_MS, priority="box")
    opt.add(formula)
    low, high = opt.minimize(term), opt.maximize(term)
    answer = opt.check()
    if answer == z3.unknown:
        raise RuntimeError(f"bounds inconclusive: {opt.reason_unknown()}")
    if answer == z3.unsat:
        return ()
    return str(low.lower()), str(high.upper())


def signatures(loop: Loop) -> tuple:
    """Equivalent variables have the same ranges. Confirm every hit by XOR."""
    pre, step, bad = relations(loop)
    return tuple((bounds(pre, x), bounds(step, y - x), bounds(bad, x))
                 for x, y in zip(loop.state, loop.next_state))


def renaming(loop: Loop, keys: tuple, prior: Loop, prior_keys: tuple) -> dict | None:
    groups = sorted(set(keys))
    left = [i for group in groups for i, key in enumerate(keys) if key == group]
    choices = [permutations(i for i, key in enumerate(prior_keys) if key == group)
               for group in groups]
    current, earlier = relations(loop), relations(prior)
    for choice in product(*choices):
        pairs = list(zip(left, (i for part in choice for i in part)))
        mapping = [(xs[i], ys[j]) for xs, ys in ((loop.state, prior.state),
                                                  (loop.next_state, prior.next_state))
                   for i, j in pairs]
        mismatch = z3.Or(*(z3.Xor(z3.substitute(a, *mapping), b)
                           for a, b in zip(current, earlier)))
        if check(mismatch) == "unsat":
            return {loop.names[i]: prior.names[j] for i, j in pairs}
    return None


class Index:
    """Compare against the frozen B1 and earlier B2 models by VC equivalence."""

    def __init__(self):
        self.buckets = defaultdict(list)

    def add(self, name: str, loop: Loop) -> dict | None:
        keys = signatures(loop)
        bucket = self.buckets[tuple(sorted(keys))]
        for prior_name, prior, prior_keys in bucket:
            mapping = renaming(loop, keys, prior, prior_keys)
            if mapping is not None:
                return dict(duplicate_of=prior_name, renaming=mapping, mismatch="unsat")
        bucket.append((name, loop, keys))
        return None


def prepare(source: Path, output: Path) -> None:
    if revision(source) != REVISION:
        raise ValueError("unexpected LaM4Inv revision")
    base = source / DIRECTORY
    for subdir, suffix in (("c", ".c"), ("c_smt2", ".c.smt")):
        ids = {int(p.name.removesuffix(suffix)) for p in (base / subdir).glob("*" + suffix)
               if p.name.removesuffix(suffix).isdigit()}
        if ids != set(range(1, 317)):
            raise ValueError(f"unexpected numbered inputs in {subdir}")

    index = Index()
    # Only compare model relations. Do not run inference or reachability on held-out cases.
    for split in (*FINAL, "core", "extended-dev"):
        for case in json.loads((ROOT / f"{split}.json").read_text(encoding="utf-8"))["cases"]:
            index.add(case["name"], parse_loop(case["spec"]))
    previous = json.loads((ROOT / "selection.json").read_text(encoding="utf-8"))["scan"]
    hashes = {r[field]: r["id"] for r in previous for field in ("source_sha256", "vc_sha256")}
    cases, ledger = [], []
    for number in range(134, 317):
        if number % 25 == 0:
            print(f"Importing {number}/316", flush=True)
        src = (base / "c" / f"{number}.c").read_bytes()
        vc = (base / "c_smt2" / f"{number}.c.smt").read_bytes()
        title = src.decode().splitlines()[0].removeprefix("//").strip()
        row = dict(id=number, family=title, source_sha256=hashlib.sha256(src).hexdigest(),
                   vc_sha256=hashlib.sha256(vc).hexdigest())
        ledger.append(row)
        if re.search(rb"\b(?:float|double)\b", src):
            row.update(split="floating-point")
            continue
        hit = hashes.get(row["source_sha256"]) or hashes.get(row["vc_sha256"])
        if hit:
            row.update(split="duplicate", duplicate_of=f"code2inv_{hit}", match="file hash")
            continue
        try:
            spec, loop, checks = import_loop(src.decode(), vc.decode(), project_bad=True)
        except (ValueError, z3.Z3Exception) as exc:
            row.update(split="unsupported", reason=str(exc).splitlines()[0])
            continue
        row.update(checks=checks)
        pre, _, bad = relations(loop)
        if check(pre) == "unsat" or check(bad) == "unsat":
            row.update(split="trivial", reason="empty entry or empty bad-state set")
            continue
        name = f"lam4inv_{number}"
        duplicate = index.add(name, loop)
        if duplicate:
            row.update(split="duplicate", **duplicate)
            continue
        case = case_for(name, spec)
        row.update(split="b2-dev", branches=len(spec["branches"]), shear="original_only" not in case)
        cases.append(case)
    if {row["id"] for row in ledger if row["split"] == "floating-point"} != FLOAT_IDS:
        raise ValueError("unexpected floating-point IDs")
    metadata = dict(upstream=UPSTREAM, revision=REVISION)
    dump(output / "selection.json", dict(**metadata, excluded_prefix=[1, 133], scan=ledger))
    dump(output / "b2-dev.json", dict(**metadata, split="b2-dev", coefficients=COEFFICIENTS, cases=cases))
    print(dict(Counter(row["split"] for row in ledger)),
          "shears", len(COEFFICIENTS) * sum(row.get("shear", False) for row in ledger))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, default=Path("build/b2/suites"))
    args = parser.parse_args()
    prepare(args.source, args.output_dir)
