"""Synthetic-Deep-Reachability. Check long reference paths without materializing them."""

import argparse
from pathlib import Path

import z3

from loopinv.challenge import verify_proof
from loopinv.m41 import digest
from loopinv.model import parse_loop
from loopinv.suites import dump
from .synthetic import branch, program

ROOT = Path(__file__).resolve().parents[1] / "benchmarks/deep-reachability"
DEPTHS = (100, 500, 1000, 5000, 10000, 100000)


def require_unsat(*formula):
    solver = z3.Solver()
    solver.set(timeout=10000)
    solver.add(*formula)
    if solver.check() != z3.unsat:
        raise ValueError("reference obligation failed")


def templates(d):
    half = d // 2
    yield ("linear", program("x", (0,), f"x < {d}", [branch(x="x+1")], f"x == {d}"),
           f"x < {d}", f"x <= {d}", [(d, 1, [1])])
    yield ("phases", program("xy", (0, 0), f"x < {d}",
           [branch(f"x < {half}", x="x+1", y="y+1"), branch(f"x >= {half}", x="x+1", y="y-1")],
           "y == 0"), "y != 0",
           f"x <= {d} and ((x <= {half} and x == y) or (x >= {half} and x+y == {d}))",
           [(half, 1, [1, 1]), (half, 2, [1, -1])])
    yield ("reset", program("xy", (0, 0), f"x < {d}",
           [branch(x="x+1", y="0"), branch(x="x+1", y="y+1")], f"y <= {d}"),
           f"y < {d}", f"x >= 0 and y <= x and x <= {d}", [(d, 2, [1, 1])])
    # Two neighboring exit bounds. The stride misses 6*d-1 and hits 6*d exactly.
    yield ("stride", program("x", (0,), f"x < {6*d-1}", [branch(x="x+6")], f"x != {6*d-1}"),
           f"x != {6*d}", "x % 6 == 0", [(d, 1, [6])])


def verify_reference(spec, ref):
    loop = parse_loop(spec)
    if "invariant" in ref:
        verify_proof(loop, ref["invariant"])
        bad = z3.Solver()
        bad.add(loop.exit_condition, z3.Not(loop.postcondition))
        if bad.check() != z3.sat:
            raise ValueError("safe control has a trivial postcondition")
        return
    # At iteration i the first coordinate is stride*i on EVERY path, including resets.
    x, after = loop.state[0], loop.next_state[0]
    stride = ref["segments"][0][2][0]
    depth = ref["depth"]
    i = z3.Int("__iteration")
    require_unsat(loop.precondition, x != 0)
    require_unsat(loop.guard, loop.transition, after != x + stride)
    require_unsat(i >= 0, i < depth, x == i*stride, loop.exit_condition)
    start = [0] * len(loop.state)
    require_unsat(*(v == a for v, a in zip(loop.state, start)), z3.Not(loop.precondition))
    total = 0
    for length, number, delta in ref["segments"]:
        if (type(length) is not int or length <= 0 or type(number) is not int
                or not 1 <= number <= loop.transition.num_args() or len(delta) != len(start)
                or any(type(v) is not int for v in delta)):
            raise ValueError("invalid reference segment")
        point = [a + i*b for a, b in zip(start, delta)]
        nxt = [v + b for v, b in zip(point, delta)]
        step = z3.And(loop.guard, loop.transition.arg(number-1))
        require_unsat(i >= 0, i < length, z3.Not(z3.substitute(
            step, *zip(loop.state + loop.next_state, point + nxt))))
        start = [a + length*b for a, b in zip(start, delta)]
        total += length
    if total != depth:
        raise ValueError("wrong reference depth")
    require_unsat(*(v == a for v, a in zip(loop.state, start)),
                  z3.Or(z3.Not(loop.exit_condition), loop.postcondition))


def generate(root):
    cases, refs = [], {}
    for d in DEPTHS:
        for family, spec, wrong, inv, segments in templates(d):
            for variant in ("a", "b"):
                name = f"{family}_{d}_{variant}"
                loop = spec
                ref = dict(invariant=inv)
                if variant == "b":
                    loop = dict(spec, post=wrong)
                    if family == "stride":
                        loop["guard"] = f"x < {6*d}"
                    ref = dict(depth=d, segments=segments)
                verify_reference(loop, ref)
                cases.append(dict(name=name, family=family, scale=d, spec=loop))
                refs[name] = ref
    dump(root / "dev.json", cases)
    dump(root / "references.json", refs)
    dump(root / "manifest.json", dict(name="Synthetic-Deep-Reachability", version=1,
                                      depths=DEPTHS, generator_sha256=digest(Path(__file__)),
                                      sha256={f: digest(root/f) for f in ("dev.json", "references.json")}))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", type=Path, default=ROOT)
    generate(parser.parse_args().output_dir)
