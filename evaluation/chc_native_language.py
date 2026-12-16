"""Finite-language elimination on original linear Horn edges, for diagnosis only."""

from __future__ import annotations

from bisect import bisect_left
from collections import deque
from itertools import combinations, product

import z3


def language(tagged, bits, mode):
    if mode == "bounds":
        return "unary"
    if tagged:
        return "local-unary"
    return "bit-pairs" if bits else "octagon"


def directions(width, bits, kind, constants):
    """Yield sparse directions and the permitted bounds in increasing order."""
    for i in range(width):
        for sign in (1, -1):
            yield ((i, sign),), constants
    if kind not in ("octagon", "bit-pairs"):
        return
    for i, j in combinations(bits if kind == "bit-pairs" else range(width), 2):
        for a, b in product((1, -1), repeat=2):
            # Over bits this threshold forbids exactly the maximizing pair.
            thresholds = (max(a, 0) + max(b, 0) - 1,) if kind == "bit-pairs" else constants
            yield ((i, a), (j, b)), thresholds


class Bounds:
    """One abstract state. Bottom represents the explicit false candidate."""

    def __init__(self, state, axes):
        self.state = state
        self.active = [(direction, limits, 0) for direction, limits in axes]
        self.bottom = True
        self.expr = z3.BoolVal(False)
        self.cache = {}

    def include(self, values):
        # Monotone elimination. A required point rules out every violated
        # predicate, including weaker bounds on the same axis if violated.
        changed = self.bottom
        active, terms = [], []
        for axis, limits, old in self.active:
            value = sum(sign * values[i] for i, sign in axis)
            pos = bisect_left(limits, value, lo=old)
            changed |= pos != old
            if pos == len(limits):
                continue
            active.append((axis, limits, pos))
            key = (axis, limits[pos])
            if key not in self.cache:
                self.cache[key] = sum(self.state[i] if s == 1 else -self.state[i]
                                      for i, s in axis) <= limits[pos]
            terms.append(self.cache[key])
        if not changed:
            raise ValueError("elimination made no progress")
        self.active, self.bottom = active, False
        self.expr = z3.And(*terms) if terms else z3.BoolVal(True)

    def display(self):
        if self.bottom:
            return "False"
        parts = []
        for axis, limits, pos in self.active:
            lhs = "".join((" + " if sign == 1 else " - ") + str(self.state[i]) for i, sign in axis)
            parts.append(f"{lhs.strip().removeprefix('+ ')} <= {limits[pos]}")
        return " and ".join(parts) or "True"


def eliminate(program, kind, budget):
    """Either certify a conjunction, or exhibit failure of every sub-conjunction.

    The current source hypothesis entails every possible inductive solution
    since each solution's conjuncts are among our survivors. Such solutions
    must accept the witnessed target. A bad edge enabled even under the
    strongest remaining hypothesis rules out the entire language immediately.
    """
    from loopinv.chc import _encode
    from loopinv.synthesis import state_values

    local = kind == "local-unary"
    state = program.loop.state[int(local):]
    bits = [i for i, s in enumerate(program.sorts) if s == "Bool"]
    axes = list(directions(len(state), bits, kind, sorted(set(program.loop.constants))))
    size = len(program.layout.relations) if local else 1
    locations = [Bounds(state, axes) for _ in range(size)]

    def endpoint(atom):
        if atom is None:
            return None, ()
        vector = program.layout.vector(atom)
        pos = program.layout.relations.index(atom.decl()) if local else 0
        return pos, tuple(_encode(t) for t in vector[int(local):])

    def at(index, values):
        return z3.substitute(locations[index].expr, *zip(state, values, strict=True))

    edges, outgoing = [], [[] for _ in locations]
    for rule in program.rules:
        src, args = endpoint(rule.source)
        dst, result = endpoint(rule.target)
        if src is not None:
            outgoing[src].append(len(edges))
        edges.append((rule, src, args, dst, result))
    queue = deque(i for i, edge in enumerate(edges) if edge[1] is None)
    pending = set(queue)
    count = 0
    while queue:
        budget.remaining_ms()
        i = queue.popleft()
        pending.remove(i)
        rule, src, args, dst, result = edges[i]
        solver = z3.Solver()
        solver.add(rule.condition)
        if src is not None:
            solver.add(at(src, args))
        if dst is not None:
            solver.add(z3.Not(at(dst, result)))
        if budget.check(solver, "verification") == z3.unsat:
            continue
        if dst is None:
            return dict(status="NO", updates=count, bad_rule=rule.index)
        locations[dst].include(state_values(solver.model(), result))
        count += 1
        # Weakening a target cannot invalidate a previously closed incoming
        # rule. Recheck this edge and all edges with a weakened source.
        for j in [i, *outgoing[dst]]:
            if j not in pending:
                queue.append(j)
                pending.add(j)

    if local:
        cert = " and ".join(f"(pc != {i} or ({b.display()}))" for i, b in enumerate(locations))
    else:
        cert = locations[0].display()
    program.check_invariant(cert, budget)
    budget.remaining_ms()
    return dict(status="YES", updates=count, certificate=cert)


def frames(loop):
    """State instantiation of the front end's equivalence-checked relation."""
    from functools import lru_cache

    @lru_cache(None)
    def frame(t):
        return tuple(z3.FreshInt("k") for _ in loop.state)

    def at(expr, t):
        return z3.substitute(expr, *zip(loop.state, frame(t), strict=True),
                             *zip(loop.next_state, frame(t+1), strict=True))

    def bad(t):
        return at(z3.And(loop.exit_condition, z3.Not(loop.postcondition)), t)

    return lambda t: at(loop.precondition, t), lambda t: at(z3.And(loop.guard, loop.transition), t), bad


def check_depth(loop, depth, budget):
    """Independent forward replay. Check all shorter prefixes, even for dead ends."""
    init, step, bad = frames(loop)
    base, induction = z3.Solver(), z3.Solver()
    base.add(init(0))
    for t in range(depth):
        base.push()
        base.add(bad(t))
        if budget.check(base, "verification") != z3.unsat:
            raise ValueError("invalid induction base")
        base.pop()
        base.add(step(t))
        induction.add(z3.Not(bad(t)), step(t))
    induction.add(bad(depth))
    if depth < 1 or budget.check(induction, "verification") != z3.unsat:
        raise ValueError("invalid induction step")


MAX_DEPTH = 8


def induction(loop, budget, limit=MAX_DEPTH):
    """Grow a safe prefix backwards from a bad state. No learned facts."""
    init, step, bad = frames(loop)
    solver = z3.Solver()
    solver.add(bad(0))
    for depth in range(1, limit+1):
        # Exclude a shortest violation at depth k-1 before extending to k.
        solver.push()
        solver.add(init(1-depth))
        if budget.check(solver, "verification") == z3.sat:
            return dict(status="CONFLICT", violation_depth=depth-1)
        solver.pop()
        solver.add(z3.Not(bad(-depth)), step(-depth))
        if budget.check(solver, "verification") == z3.unsat:
            check_depth(loop, depth, budget)
            budget.remaining_ms()
            return dict(status="INDUCTIVE", depth=depth)
    return dict(status="OPEN", depth=limit)


def diagnose(program, mode, budget, emit):
    if mode == "induction":
        emit(**induction(program.loop, budget))
        return
    if mode not in ("bounds", "relations"):
        raise ValueError(mode)
    bits = program.sorts.count("Bool")
    kind = language(program.layout.tagged, bits, mode)
    emit(language=kind, width=len(program.loop.state), constants=len(program.loop.constants))
    result = eliminate(program, kind, budget)
    emit(**result, checks=budget.queries["verification"])


if __name__ == "__main__":
    import argparse
    from pathlib import Path
    from . import chc_native_gap as run
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=run.OUT)
    parser.add_argument("--workers", type=int, default=14)
    args = parser.parse_args()
    run.run(args.output, args.workers, ("induction",))
