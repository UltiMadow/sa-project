"""Generate Synthetic-Falsification v1 and independently check its ground truth."""

from __future__ import annotations

import argparse
import json
import random
from pathlib import Path

import z3

from loopinv.challenge import verify_proof
from loopinv.ice import Budget
from loopinv.m41 import digest
from loopinv.model import parse_loop
from loopinv.suites import dump
from loopinv.trace import certify, check_trace

ROOT = Path(__file__).resolve().parents[1] / "benchmarks/synthetic-falsification"
SEED = 70102
VERSION = 1
COUNTS = {"dev": (6, 12, 10, 10, 7), "test": (4, 8, 5, 5, 3)}
FAMILIES = ("shallow", "deep", "branching", "arithmetic", "unreachable")


def program(names, start, guard, branches, post, **extra):
    pre = " and ".join(f"{x} == {v}" for x, v in zip(names, start, strict=True))
    return dict(variables=list(names), pre=pre, guard=guard, branches=branches, post=post, **extra)


def branch(when="True", **updates):
    return dict(when=when, updates=updates)


def development():
    for d in range(3):
        yield "shallow", "early-stop", program("x", (0,), "x < 4", [branch(x="x+1")],
            f"x < {d}", exit=f"x >= {d}"), [(i,) for i in range(d+1)]
        yield "shallow", "swap", program("ixy", (0, 1, 2), f"i < {d}",
            [branch(i="i+1", x="y", y="x")], f"x != {1 + d%2}"), [
                (i, 1+i%2, 2-i%2) for i in range(d+1)]
    for d in (5, 10, 25, 50, 100, 75):
        yield "deep", "countdown", program("x", (d,), "x > 0", [branch(x="x-1")],
            "x > 0"), [(d-i,) for i in range(d+1)]
        yield "deep", "meeting", program("xy", (0, 3*d), "x < y",
            [branch(x="x+2", y="y-1")], "x > y"), [(2*i, 3*d-i) for i in range(d+1)]
    for d in (3, 5, 8, 12, 20):
        # Only the all-increment path reaches y == d. A reset loses at least one step.
        yield "branching", "reset", program("iy", (0, 0), f"i < {d}",
            [branch(i="i+1", y="0"), branch(i="i+1", y="y+1")],
            f"y < {d}"), [(i, i) for i in range(d+1)]
        # Two choices at every step. To fail, the correct choice must alternate.
        yield "branching", "alternate", program("ipz", (0, 0, 0), f"i < {d}",
            [branch("p == 0", i="i+1", p="1"), branch("p == 1", i="i+1", p="0"),
             branch(i="i+1", z="1")], "z == 1"), [(i, i%2, 0) for i in range(d+1)]
    for a in range(2, 7):
        d = a + 2
        bound = a*d - 1
        yield "arithmetic", "overshoot", program("x", (0,), f"x < {bound}",
            [branch(x=f"x+{a}")], f"x == {bound}"), [(i*a,) for i in range(d+1)]
        yield "arithmetic", "drift", program("iy", (0, d-1), f"i < {d}",
            [branch(i="i+1", y=f"y+{a}")], f"y >= {a+1}*i"), [(i, d-1+a*i) for i in range(d+1)]
    for a in range(1, 5):
        yield "unreachable", "nonnegative", program("iy", (0, 0), "i < 9",
            [branch(i="i+1", y=f"y+{a}"), branch(i="i+1")], "y >= 0"), "y >= 0"
    for a in range(1, 4):
        yield "unreachable", "conservation", program("xy", (0, 2*a), "x < 7",
            [branch(x="x+1", y="y-1"), branch(x="x+2", y="y-2")],
            f"x+y == {2*a}"), f"x+y == {2*a}"


def reserved():
    # Disjoint update/guard templates, not another selection of parameters for development.
    for d in (0, 1, 2, 3):
        first = min(d, 2)
        a = d+2
        yield "shallow", "doubling", program("x", (a,), f"x < {a*2**first}",
            [branch(x="2*x")], f"x != {a*2**first}"), [(a*2**i,) for i in range(first+1)]
    for d in (5, 10, 25, 50, 100, 15, 40, 80):
        yield "deep", "fast-lane", program("x", (0,), f"x < {3*d}",
            [branch(x="x+1"), branch(x="x+3")], f"x != {3*d}"), [(3*i,) for i in range(d+1)]
    for d in (4, 6, 9, 14, 24):
        # Only resetting the accumulator on the first step yields this final value.
        yield "branching", "one-cut", program("iy", (0, d), f"i < {d}",
            [branch(i="i+1", y="y+2"), branch(i="i+1", y="1")],
            f"y != {2*d-1}"), [(0, d)] + [(i, 2*i-1) for i in range(1, d+1)]
    for d in range(4, 9):
        yield "arithmetic", "triangle", program("ix", (0, 0), f"i < {d}",
            [branch(i="i+1", x="x+i")], f"x >= {d*(d-1)//2+1}"), [
                (i, i*(i-1)//2) for i in range(d+1)]
    for a in range(1, 4):
        yield "unreachable", "reflection", program("ix", (0, a), "i < 12",
            [branch(i="i+1", x="-x")], f"x >= {-a}"), f"x >= {-a} and x <= {a}"


def exclude_shorter(loop, depth):
    """One non-incremental query for ANY shorter path. An early exit needs no suffix."""
    if depth == 0:
        return
    states = [tuple(z3.Int(f"__ref_{i}_{j}") for j in range(len(loop.names))) for i in range(depth)]

    def at(expr, i):
        return z3.substitute(expr, *zip(loop.state, states[i]))

    bad = z3.And(loop.exit_condition, z3.Not(loop.postcondition))
    goal = at(bad, depth-1)
    for i in reversed(range(depth-1)):
        step = z3.substitute(loop.transition,
                             *zip(loop.state + loop.next_state, states[i] + states[i+1]))
        goal = z3.Or(at(bad, i), z3.And(at(loop.guard, i), step, goal))
    solver = z3.Solver()
    solver.set(timeout=10000)
    solver.add(at(loop.precondition, 0), goal)
    if solver.check() != z3.unsat:
        raise ValueError("could not exclude an earlier error")


def check_reference(spec, reference):
    loop = parse_loop(spec)
    if "trace" in reference:
        check_trace(loop, reference["trace"])
        exclude_shorter(loop, reference["trace"]["depth"])
    else:
        verify_proof(loop, reference["invariant"])
        solver = z3.Solver()
        solver.set(timeout=10000)
        solver.add(loop.exit_condition, z3.Not(loop.postcondition))
        if solver.check() != z3.sat:
            raise ValueError("safe control must have a satisfiable bad exit")


def generate(root):
    rng = random.Random(SEED)
    hashes = {}
    seen = set()
    for split, factory in (("dev", development), ("test", reserved)):
        cases, answers = [], {}
        for family, template, spec, witness in factory():
            name = f"{split}_{len(cases)+1:02}"
            if template in seen:
                raise ValueError("template leakage")
            cases.append(dict(name=name, family=family, template=template, spec=spec))
            ref = (dict(invariant=witness) if isinstance(witness, str) else
                   dict(trace=certify(parse_loop(spec), witness, "reference", Budget(10000))))
            check_reference(spec, ref)
            answers[name] = ref
        if tuple(sum(c["family"] == f for c in cases) for f in FAMILIES) != COUNTS[split]:
            raise ValueError("wrong suite sizes")
        seen.update(c["template"] for c in cases)
        rng.shuffle(cases)
        for filename, data in ((f"{split}.json", cases), (f"{split}-references.json", answers)):
            dump(root / filename, data)
            hashes[filename] = digest(root / filename)
    dump(root / "manifest.json", dict(name="Synthetic-Falsification", version=VERSION, seed=SEED,
                                      sha256=hashes, generator_sha256=digest(Path(__file__))))


def load_cases(split, *, references=False, root=ROOT):
    filename = f"{split}{'-references' if references else ''}.json"
    manifest = json.loads((root / "manifest.json").read_text(encoding="utf-8"))
    path = root / filename
    if (manifest["version"] != VERSION or manifest["seed"] != SEED
            or manifest["sha256"][filename] != digest(path)):
        raise ValueError("changed Synthetic-Falsification manifest or data")
    return json.loads(path.read_text(encoding="utf-8"))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", type=Path, default=ROOT)
    generate(parser.parse_args().output_dir)
