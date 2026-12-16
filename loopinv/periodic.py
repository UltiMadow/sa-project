"""Infer affine envelopes indexed by the residue of a branch expression."""

from __future__ import annotations

from dataclasses import dataclass
from itertools import combinations
from math import gcd

import z3

from .congruence import Congruence
from .ice import Predicate, dot
from .model import ExpressionParser, Linear
from .piecewise import ClauseGuide
from .trace import TraceFound

MAX_MODULUS = 16
MAX_BRANCHES = 16
MAX_DIRECTIONS = 16
MAX_PREFIX = 48
MAX_ROUNDS = 8
GENERATION_MS = 500


@dataclass(frozen=True)
class PhaseBound:
    """region and residue => bound. A missing bound excludes the phase."""
    phase: tuple[Predicate | Congruence, ...]
    bound: Predicate | None

    def encode(self, state):
        return z3.Implies(z3.And(*(a.encode(state) for a in self.phase)),
                          False if self.bound is None else self.bound.encode(state))

    def holds(self, point):
        return not all(a.holds(point) for a in self.phase) or (
            self.bound is not None and self.bound.holds(point))

    def display(self, names):
        guard = " and ".join(a.display(names) for a in self.phase) or "True"
        rhs = "False" if self.bound is None else self.bound.display(names)
        return f"(not ({guard}) or {rhs})"


@dataclass(frozen=True)
class PrefixTail:
    """A finite set of points, followed by an unbounded candidate region."""
    prefix: tuple[tuple[int, ...], ...]
    tail: tuple[Predicate | Congruence, ...]

    def encode(self, state):
        return z3.Or(z3.And(*(a.encode(state) for a in self.tail)),
                     *(z3.And(*(x == v for x, v in zip(state, point))) for point in self.prefix))

    def holds(self, point):
        return point in self.prefix or all(a.holds(point) for a in self.tail)

    def display(self, names):
        parts = [" and ".join(a.display(names) for a in self.tail)]
        parts.extend(" and ".join(f"{x} == {v}" for x, v in zip(names, point))
                     for point in self.prefix)
        return "(" + " or ".join(f"({p})" for p in parts) + ")"


def _affine(term, state):
    """Read an affine Z3 term, including guards imported without affine AST hints."""
    if z3.is_int_value(term):
        return Linear((0,)*len(state), term.as_long())
    if z3.is_const(term):
        coefficients = tuple(int(x.eq(term)) for x in state)
        return Linear(coefficients) if any(coefficients) else None
    if z3.is_mul(term) and term.num_args() == 2 and z3.is_int_value(term.arg(0)):
        child = _affine(term.arg(1), state)
        return child.scale(term.arg(0).as_long()) if child else None
    if z3.is_add(term):
        result = Linear((0,)*len(state))
        for part in term.children():
            child = _affine(part, state)
            if child is None:
                return None
            result = result.add(child)
        return result
    return None


def _tests(guards):
    for g in guards:
        if z3.is_and(g) or z3.is_or(g) or z3.is_not(g):
            yield from _tests(g.children())
        elif g.num_args() == 2:
            yield g


def _partition(loop, guards):
    """Use one residue clock and, optionally, one monotone threshold."""
    clock, support, cut = None, (), None
    for test in _tests(guards):
        lhs, rhs = test.children()
        if z3.is_mod(rhs):
            lhs, rhs = rhs, lhs
        if z3.is_mod(lhs) and clock is None:
            term, divisor = lhs.children()
            if not z3.is_int_value(divisor) or not 2 <= divisor.as_long() <= MAX_MODULUS:
                continue
            m = divisor.as_long()
            base = _affine(z3.simplify(term), loop.state)
            if base is None:
                continue
            bounds = ()
            if z3.is_eq(test) and not z3.is_int_value(z3.simplify(rhs)):
                other_mod = z3.is_mod(rhs) and rhs.arg(1).eq(divisor)
                other = _affine(z3.simplify(rhs.arg(0) if other_mod else rhs), loop.state)
                if other is None:
                    continue
                base = base.add(other.scale(-1))
                # u % m == v is equivalent to congruence only for 0 <= v < m.
                # These bounds are part of the candidate and must also pass all VCs.
                if not other_mod:
                    bounds = (Predicate(other.coefficients, m-1-other.constant),
                              Predicate(other.scale(-1).coefficients, other.constant))
            if any(c % m for c in base.coefficients):
                clock, support = Congruence(base.coefficients, m, 0), bounds
        elif (cut is None and loop.deltas and not (z3.is_mod(lhs) or z3.is_mod(rhs))
              and (z3.is_ge(test) or z3.is_gt(test) or z3.is_le(test) or z3.is_lt(test))):
            diff = _affine(z3.simplify(lhs-rhs), loop.state)
            if diff is None or not any(diff.coefficients):
                continue
            if z3.is_ge(test) or z3.is_gt(test):
                diff = diff.scale(-1)
            limit = -diff.constant - int(z3.is_gt(test) or z3.is_lt(test))
            changes = [dot(diff.coefficients, d) for d in loop.deltas]
            if min(changes) >= 0 and max(changes) > 0:
                cut = Predicate(diff.coefficients, limit)
            elif max(changes) <= 0 and min(changes) < 0:
                cut = Predicate(diff.scale(-1).coefficients, -limit-1)
    return clock, support, cut


def _possible(solver, condition, budget):
    solver.push()
    solver.add(condition)
    result = budget.check(solver, "generation") == z3.sat
    solver.pop()
    return result


def _graph(loop, guards, phases, region, support, budget):
    """Keep every feasible translation within the region, including nondeterminism."""
    state = loop.state
    edges = []
    for guard, delta in zip(guards, loop.deltas, strict=True):
        solver = z3.Solver()
        solver.add(loop.guard, guard, *(a.encode(state) for a in support))
        after = tuple(x+d for x, d in zip(state, delta))
        for a in region:
            solver.add(a.encode(state), a.encode(after))
        step = dot(phases[0].coefficients, delta)
        for r, phase in enumerate(phases):
            if _possible(solver, phase.encode(state), budget):
                edges.append((r, (r+step) % len(phases), delta))
    return edges


def _cycles(edges):
    """Extract simple translation cycles in deterministic parts of the graph."""
    outgoing = {}
    for src, dst, delta in edges:
        outgoing.setdefault(src, set()).add((dst, delta))
    seen = set()
    for start in outgoing:
        node, path = start, []
        while node not in seen and len(outgoing.get(node, ())) == 1:
            seen.add(node)
            (target, delta), = outgoing[node]
            path.append((node, delta))
            node = target
        for i, (r, _) in enumerate(path):
            if r == node:
                yield tuple(map(sum, zip(*(d for _, d in path[i:]))))
                break


def _directions(cycle):
    # Sparse orthogonal directions. A stationary coordinate is its own relation.
    for i, value in enumerate(cycle):
        if not value:
            yield tuple(int(k == i) for k in range(len(cycle)))
    for i, j in combinations(range(len(cycle)), 2):
        a, b = cycle[i], cycle[j]
        if a and b:
            g = gcd(a, b) * (1 if b > 0 else -1)
            yield tuple(b//g if k == i else -a//g if k == j else 0 for k in range(len(cycle)))


def _envelope(edges, seeds, direction, size):
    """Max-plus closure. One more improvement after m-1 passes means a positive cycle."""
    bounds = dict(seeds)
    for _ in range(size):
        updated = dict(bounds)
        for src, dst, delta in edges:
            if src in bounds:
                value = bounds[src] + dot(direction, delta)
                updated[dst] = max(updated.get(dst, value), value)
        if updated == bounds:
            return bounds
        bounds = updated
    return {}


def _project(entry, state, phases, roots, edges, direction, budget):
    seeds = {}
    for r in roots:
        opt = z3.Optimize()
        opt.add(entry, phases[r].encode(state))
        objective = opt.maximize(Linear(direction).encode(state))
        if budget.check(opt, "generation") != z3.sat or not z3.is_int_value(objective.upper()):
            return {}
        seeds[r] = objective.upper().as_long()
    return _envelope(edges, seeds, direction, len(phases))


def _bounds(entry, state, region, phases, edges, directions, budget):
    solver = z3.Solver()
    solver.add(entry)
    roots = [i for i, p in enumerate(phases) if _possible(solver, p.encode(state), budget)]
    reachable = _envelope(edges, dict.fromkeys(roots, 0), (0,)*len(state), len(phases))
    result = [PhaseBound(region + (p,), None) for r, p in enumerate(phases) if r not in reachable]
    for direction in directions:
        opposite = tuple(-a for a in direction)
        upper = _project(entry, state, phases, roots, edges, direction, budget)
        lower = _project(entry, state, phases, roots, edges, opposite, budget)
        groups = {}
        for r in reachable:
            if r in upper and r in lower and upper[r] == -lower[r]:
                items = [Predicate(direction, upper[r], equality=True)]
            else:
                items = [Predicate(d, values[r]) for d, values in ((direction, upper), (opposite, lower))
                         if r in values]
            for atom in items:
                groups.setdefault(atom, []).append(r)
        for atom, indices in groups.items():
            if len(indices) == len(reachable):
                result.append(PhaseBound(region, atom))
            else:
                result.extend(PhaseBound(region + (phases[r],), atom) for r in indices)
    return result, roots


def _translations(loop, guards, clock, support, cut, budget):
    phases = [Congruence(clock.coefficients, clock.modulus, i) for i in range(clock.modulus)]
    regions = [(cut,), (Predicate(cut.coefficients, cut.bound, negated=True),)] if cut else [()]
    pool, partitions, directions = list(support), [], {}
    # A loop guard may allow the final step to overshoot its threshold.
    for guard in loop.guard_bounds:
        change = max(dot(guard.coefficients, d) for d in loop.deltas)
        pool.append(Predicate(guard.coefficients, change - guard.constant))
    background = len(pool)
    state, incoming = loop.state, loop.precondition
    for region in regions:
        edges = _graph(loop, guards, phases, region, support, budget)
        cycles = list(dict.fromkeys(_cycles(edges)))
        for cycle in cycles:
            for direction in _directions(cycle):
                if len(directions) >= MAX_DIRECTIONS:
                    break
                directions[direction] = None
        entry = z3.And(incoming, *(a.encode(state) for a in region))
        bounds, roots = _bounds(entry, state, region, phases, edges, directions, budget)
        pool.extend(bounds)
        partitions.append(dict(kind="translation", clock=clock.display(loop.names),
                               region=region[0].display(loop.names) if region else "True",
                               roots=roots, edges=len(edges), cycles=cycles))
        if region != regions[-1]:
            # Enter the next region either directly or through a real crossing step.
            step = z3.And(loop.guard, loop.transition, region[0].encode(state),
                          *(c.encode(state) for c in pool))
            state = loop.next_state
            initial = z3.substitute(loop.precondition, *zip(loop.state, state))
            incoming = z3.Or(initial, step)
    return (pool, partitions) if len(pool) > background else ([], [])


def _prefix_tail(loop, clock, support, budget, trace_depth):
    """For coupled updates, propose a finite prefix and a monotone tail.

    The exit supplies a possible cut, never an assumption that the loop halts.
    Enumerate small frontiers only. The teacher must establish closure of the tail.
    """
    parser = ExpressionParser(loop.names)
    if loop.explicit_exit is None:
        return [], []
    bounds = parser.bounds(loop.syntax.conditions[1])
    cuts = [b for b in bounds
            if b.coefficients.count(-1) == 1 and sum(map(abs, b.coefficients)) == 1]
    units = tuple(parser.variables.values())
    for cut in cuts:
        index = cut.coefficients.index(-1)
        unit = units[index].coefficients
        if all(u[index] == Linear(unit, 1) for u in loop.syntax.updates):
            # Keep a single-point exit in the exact prefix.
            if cut.scale(-1) in bounds:
                cut = Linear(cut.coefficients, cut.constant+1)
            break
    else:
        return [], []

    def enumerate_points(condition, state, limit):
        solver = z3.Solver()
        solver.add(condition)
        while budget.check(solver, "generation") == z3.sat:
            model = solver.model()
            point = tuple(model.eval(x, model_completion=True).as_long() for x in state)
            yield point
            if limit <= 0:
                return
            limit -= 1
            solver.add(z3.Or(*(x != v for x, v in zip(state, point))))

    # All edges advance the clock by one. Pop the earliest clock value first,
    # keeping a shortest concrete path for each point even with several entries.
    frontier = {p: [p] for p in enumerate_points(loop.precondition, loop.state, MAX_PREFIX)}
    bad = z3.And(loop.exit_condition, z3.Not(loop.postcondition))
    prefix, tail = set(), set()
    while frontier:
        if len(prefix) + len(frontier) + len(tail) > MAX_PREFIX:
            return [], []
        budget.remaining_ms()
        point = min(frontier, key=lambda p: (p[index], p))
        path = frontier.pop(point)
        if trace_depth is not None and len(path)-1 <= trace_depth:
            substitution = zip(loop.state, map(z3.IntVal, point))
            if z3.is_true(z3.simplify(z3.substitute(bad, *substitution))):
                # The outer driver still has to certify every step and the bad exit.
                raise TraceFound(path, "periodic-prefix")
        if point[index] >= cut.constant:
            tail.add(point)
            continue
        prefix.add(point)
        condition = z3.And(loop.guard, loop.transition, *(x == v for x, v in zip(loop.state, point)))
        for successor in enumerate_points(condition, loop.next_state, MAX_PREFIX):
            if successor not in frontier or len(frontier[successor]) > len(path)+1:
                frontier[successor] = path + [successor]
    if not prefix or not tail:
        return [], []
    residues = {dot(clock.coefficients, p) % clock.modulus for p in tail}
    if len(residues) != 1:
        return [], []
    invariant = [*support, Congruence(clock.coefficients, clock.modulus, residues.pop())]
    for i, axis in enumerate(units):
        if not any(a.coefficients[i] for a in support):
            invariant.append(Predicate(axis.scale(-1).coefficients, -min(p[i] for p in tail)))
    return [PrefixTail(tuple(sorted(prefix)), tuple(invariant))], [
        dict(kind="prefix-tail", clock=clock.display(loop.names), prefix=len(prefix),
             frontier=len(tail), cut=Predicate(cut.coefficients, -cut.constant).display(loop.names))]


def proposals(loop, budget, *, trace_depth=None):
    if not loop.syntax or not 1 <= len(loop.syntax.updates) <= MAX_BRANCHES:
        return [], []
    branches = loop.transition.children()
    if len(branches) != len(loop.syntax.updates) or not all(z3.is_and(b) for b in branches):
        return [], []
    guards = [b.arg(0) for b in branches]
    if not any("(mod " in g.sexpr() for g in guards):
        return [], []
    clock, support, cut = _partition(loop, guards)
    if clock is None:
        return [], []
    if loop.deltas:
        return _translations(loop, guards, clock, support, cut, budget)
    return _prefix_tail(loop, clock, support, budget, trace_depth)


class PeriodicGuide(ClauseGuide):
    max_rounds = MAX_ROUNDS
    generation_ms = GENERATION_MS
    required = (PhaseBound, PrefixTail)
    missing = "no periodic clauses"

    def __init__(self, *, recover_traces=False, max_depth=None):
        super().__init__()
        self.trace_depth = None
        if recover_traces:
            self.trace_depth = MAX_PREFIX if max_depth is None else min(max_depth, MAX_PREFIX)

    def generate(self, loop, budget):
        return proposals(loop, budget, trace_depth=self.trace_depth)
