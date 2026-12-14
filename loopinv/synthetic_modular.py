"""Synthetic-Modular: 24 safe loops and 6 witnessed failures over six periods."""

from __future__ import annotations

import argparse
from pathlib import Path

from .challenge import verify_proof, witness
from .m5 import MANIFEST
from .model import parse_loop
from .suites import dump

PERIODS = (2, 3, 4, 5, 7, 8)
FAMILIES = ("stride", "relation", "cycle", "phase", "bug")


def make_case(family: str, m: int) -> tuple[dict, str | None, int]:
    """Return input, independent reference invariant (if safe) and feasible trace length."""
    start = 1 - m
    if family == "stride":
        steps = 31
        end = start + steps*m
        spec = dict(variables=["x"], pre=f"x == {start}", guard=f"x < {end}",
                    branches=[dict(updates={"x": f"x + {m}"})], post=f"x == {end}")
        ref = f"x <= {end} and x % {m} == {start % m}"
    elif family == "relation":
        # Both nondeterministic branches advance the projection by exactly m.
        # The individual coordinates have no fixed starting values.
        sign = 1 if m % 2 else -1
        term = "x + y" if sign == 1 else "x - y"
        steps = 23
        end = start + steps*m
        moves = [dict(updates={"x": f"x + {m-sign*d}", "y": f"y + {d}"}) for d in (1, -1)]
        spec = dict(variables=["x", "y"], pre=f"{term} == {start}", guard=f"{term} < {end}",
                    branches=moves, post=f"{term} == {end}")
        ref = f"{term} <= {end} and ({term}) % {m} == {start % m}"
    elif family == "cycle":
        steps = m * 7
        spec = dict(variables=["i", "b"], pre=f"i == 0 and b == {m-1}", guard=f"i < {steps}",
                    branches=[dict(when=f"b == {m-1}", updates={"b": "0", "i": "i+1"}),
                              dict(when=f"b != {m-1}", updates={"b": "b+1", "i": "i+1"})],
                    post=f"b == {m-1}")
        ref = f"i <= {steps} and 0 <= b and b <= {m-1} and (i - b) % {m} == 1"
    elif family == "phase":
        # A single global congruence cannot describe the unit-stride prefix.
        threshold = 17
        end = threshold + 23*m
        steps = threshold - start + 23
        spec = dict(variables=["x"], pre=f"x == {start}", guard=f"x < {end}",
                    branches=[dict(when=f"x < {threshold}", updates={"x": "x+1"}),
                              dict(when=f"x >= {threshold}", updates={"x": f"x+{m}"})],
                    post=f"x == {end}")
        ref = f"x <= {end} and (x < {threshold} or x % {m} == {threshold % m})"
    elif family == "bug":
        # A forbidden overshoot, a wrong expected difference, or a wrong final phase.
        steps = 2
        if m in (2, 5):
            spec = dict(variables=["x"], pre="x == 0", guard=f"x < {2*m-1}",
                        branches=[dict(updates={"x": f"x+{m}"})], post=f"x == {2*m-1}")
        elif m in (3, 7):
            spec = dict(variables=["x", "y"], pre="x == y", guard=f"x-y < {2*m}",
                        branches=[dict(updates={"x": f"x+{m+1}", "y": "y+1"}),
                                  dict(updates={"x": f"x+{m+2}", "y": "y+1"})],
                        post=f"x-y == {2*m}")
        else:
            spec = dict(variables=["i", "b"], pre=f"i == 0 and b == {m-1}", guard="i < 2",
                        branches=[dict(when=f"b == {m-1}", updates={"b": "0", "i": "i+1"}),
                                  dict(when=f"b != {m-1}", updates={"b": "b+1", "i": "i+1"})],
                        post="b == 0")
        ref = None
    else:
        raise ValueError(f"unknown family {family}")
    return spec, ref, steps


def manifest():
    cases = []
    for family in FAMILIES:
        for m in PERIODS:
            spec, ref, steps = make_case(family, m)
            cases.append(dict(name=f"{family}_{m}", family=family, period=m, spec=spec,
                              expected="valid" if ref else "invalid", reference=ref, steps=steps))
    return dict(name="Synthetic-Modular", version=1, cases=cases)


def validate(data: dict):
    if data != manifest():
        raise ValueError("Synthetic-Modular manifest differs from generator")
    checks = exits = 0
    errors = {}
    for case in data["cases"]:
        loop = parse_loop(case["spec"])
        invalid = case["expected"] == "invalid"
        trace = witness(loop, case["steps"], error=invalid)
        if invalid:
            errors[case["name"]] = trace
        else:
            checks += len(verify_proof(loop, case["reference"]))
            exits += 1
    return dict(reference_queries=checks, reachable_safe_exits=exits, error_traces=errors)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=MANIFEST)
    args = parser.parse_args()
    data = manifest()
    report = validate(data)
    dump(args.output, data)
    print(f"Verified {report['reference_queries']} reference VCs and {len(report['error_traces'])} bugs.")
