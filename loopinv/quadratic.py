"""Summarize deterministic affine phases by constant first or second differences."""

from __future__ import annotations

from dataclasses import dataclass
from math import gcd, isqrt

import z3

from .algebra import nullspace
from .congruence import Congruence
from .ice import Predicate, dot
from .model import ExpressionParser, Linear
from .piecewise import ClauseGuide
from .stride import StrideInvariant, _arms, _Unsupported

MAX_PHASES = 12
MAX_BRANCHES = 6
MAX_VARIABLES = 8
MAX_BITS = 256
MAX_ROUNDS = 8
GENERATION_MS = 300


@dataclass(frozen=True)
class SquareEquality:
    left: Linear
    clock: Linear
    factor: int

    def encode(self, state):
        x = self.clock.encode(state)
        return self.left.encode(state) == self.factor * (x*x)

    def holds(self, point):
        return (dot(self.left.coefficients, point) + self.left.constant
                == self.factor * (dot(self.clock.coefficients, point) + self.clock.constant)**2)

    def display(self, names):
        x = self.clock.display(names)
        scale = "" if self.factor == 1 else f"{self.factor}*"
        return f"{self.left.display(names)} == {scale}({x})**2"


@dataclass(frozen=True)
class Trajectory(StrideInvariant):
    cells: tuple[tuple[Predicate | Congruence | SquareEquality, ...], ...]


def _axis(width, index, scale=1):
    return tuple(scale if i == index else 0 for i in range(width))


def _sub(a, b):
    return tuple(x-y for x, y in zip(a, b))


def _apply(update, vector):
    return tuple(dot(u.coefficients, vector) for u in update)


def _at(point, delta, drift, k):
    return tuple(x + d*k + q*(k*(k-1)//2) for x, d, q in zip(point, delta, drift))


def _events(a, b, c):
    """Positive integer positions at which the sign of a*k^2+b*k+c can change."""
    if not a:
        if b:
            root = (-c)//b
            yield from (root, root+1)
        return
    if a < 0:
        a, b, c = -a, -b, -c
    disc = b*b - 4*a*c
    if disc < 0:
        return
    # Replacing sqrt by isqrt shifts either rounded root by at most one.
    # Include the root itself for isolated equality and the next integer for >.
    radius = isqrt(disc)
    for side in (-radius, radius):
        root = (-b+side)//(2*a)
        yield from (root-1, root, root+1, root+2)


def _duration(guard, point, delta, drift):
    """First positive integer at which the selected convex arm becomes false."""
    changes = set()
    for atom in guard:
        a = dot(atom.coefficients, drift)
        b = 2*dot(atom.coefficients, delta)-a
        c = 2*(dot(atom.coefficients, point)-atom.bound)
        changes.update(_events(a, b, c))
    for k in sorted(n for n in changes if n > 0):
        target = _at(point, delta, drift, k)
        if not all(p.holds(target) for p in guard):
            return k
    return None


def _clock(delta, drift):
    # A change of coordinates may hide every unit clock. Any c with
    # c·q = 0 and c·d != 0 still gives an affine time coordinate.
    for i, d in enumerate(delta):
        if d and not drift[i]:
            return _axis(len(delta), i)
    for direction in nullspace([drift], len(delta)):
        if dot(direction, delta):
            return direction
    return None


def _cell(point, delta, drift, clock, length):
    """Eliminate k using x = x0 + h*k, including negative and non-unit h."""
    width = len(point)
    if length == 1:
        return tuple(Predicate(_axis(width, i), x, equality=True) for i, x in enumerate(point))
    x0, h = dot(clock, point), dot(clock, delta)
    sign = 1 if h > 0 else -1
    direction = tuple(sign*c for c in clock)
    atoms = [Predicate(tuple(-c for c in direction), -sign*x0)]
    if length is not None:
        atoms.append(Predicate(direction, sign*(x0+h*(length-1))))
    if abs(h) > 1:
        atoms.append(Congruence(clock, abs(h), x0))
    # The clock value and the remaining coordinates determine the pivot.
    pivot = max(i for i, c in enumerate(clock) if c)
    for i, (initial, d, q) in enumerate(zip(point, delta, drift)):
        if i == pivot:
            continue
        # 2h²(v-v0) = q(x-x0)² + h(2d-q)(x-x0).
        coeff = [(2*q*x0 - h*(2*d-q))*c for c in clock]
        coeff[i] += 2*h*h
        rhs = 2*h*h*initial + q*x0*x0 - h*(2*d-q)*x0
        scale = gcd(*coeff, q, rhs)
        lhs = tuple(c//scale for c in coeff)
        if q:
            atoms.append(SquareEquality(Linear(lhs, -rhs//scale), Linear(clock), q//scale))
        else:
            atoms.append(Predicate(lhs, rhs//scale, equality=True))
    return tuple(atoms)


def _trace(loop, initial, guards, budget):
    """Build a union of whole phases; a transient or reset may take one step."""
    if not loop.syntax.updates:
        return [], []
    cells, phases, seen = [], [], set()
    point = initial
    while point not in seen:
        budget.remaining_ms()
        if len(cells) == MAX_PHASES or any(abs(x).bit_length() > MAX_BITS for x in point):
            return [], []
        seen.add(point)
        active = [(i, g) for i, arms in enumerate(guards) for g in arms
                  if all(p.holds(point) for p in g)]
        if not active:
            cells.append(_cell(point, (), (), None, 1))
            phases.append(dict(branch=0, start=point, length=1, clock=None, degree=0))
            break
        if len(active) != 1:
            return [], []
        number, guard = active[0]
        update = loop.syntax.updates[number]
        nxt = tuple(dot(u.coefficients, point) + u.constant for u in update)
        delta = _sub(nxt, point)
        drift = _sub(_apply(update, delta), delta)
        clock = _clock(delta, drift)
        # If A*q = q then every subsequent difference is d + k*q.
        if clock is None or _apply(update, drift) != drift:
            length = 1
        else:
            length = _duration(guard, point, delta, drift)
        cell = _cell(point, delta, drift, clock, length)
        cells.append(cell)
        degree = 0 if length == 1 else 2 if any(drift) else 1
        phases.append(dict(branch=number+1, start=point, length=length,
                           clock=Linear(clock).display(loop.names) if degree else None, degree=degree,
                           delta=delta, drift=drift))
        if length is None:
            break
        point = _at(point, delta, drift, length)
    return [Trajectory(tuple(cells))], phases



def _feedback(loop, initial, guards, budget):
    """Let ICE select an inductive subset of exit and one-step guard bounds."""
    clauses = []
    # At an explicit checkpoint Q need only hold when E is true.
    try:
        safe = _arms(loop.exit_condition, loop.state, negated=True) + _arms(loop.postcondition, loop.state)
        if safe and all(safe):
            clauses.append(StrideInvariant(tuple(safe)))
    except _Unsupported:
        pass
    for i, x in enumerate(initial):
        for sign in (1, -1):
            clauses.append(Predicate(_axis(len(initial), i, sign), sign*x))
    for branch, arms in zip(loop.transition.children(), guards):
        budget.remaining_ms()
        # Use the original simultaneous assignments, even when another branch
        # contains an imported non-affine operation such as integer division.
        equations = branch.children()[1:]
        if len(equations) != len(loop.state) or not all(
                z3.is_eq(e) and e.arg(0).eq(v) for e, v in zip(equations, loop.next_state)):
            continue
        after = tuple(e.arg(1) for e in equations)
        for arm in arms:
            for p in arm:
                term = Linear(p.coefficients)
                change = z3.simplify(term.encode(after)-term.encode(loop.state), som=True)
                if z3.is_int_value(change):
                    limit = max(dot(p.coefficients, initial), p.bound + change.as_long())
                    clauses.append(Predicate(p.coefficients, limit))
    return list(dict.fromkeys(clauses)), [dict(kind="feedback")]


def proposals(loop, budget):
    syntax = loop.syntax
    if (not syntax or len(loop.names) > MAX_VARIABLES or
            not 1 <= loop.transition.num_args() <= MAX_BRANCHES):
        return [], []
    if syntax.updates:
        # Keep translations and pure constant resets in the existing guides.
        if all(not any(v.coefficients) or v.coefficients == _axis(len(loop.names), i)
               for u in syntax.updates for i, v in enumerate(u)):
            return [], []
    # A singleton under conjunctive affine bounds needs both signs in
    # each column. Skip obviously unbounded entries before touching Z3.
    bounds = ExpressionParser(loop.names).bounds(syntax.entry)
    if any(not all(any(sign*b.coefficients[i] > 0 for b in bounds) for sign in (1, -1))
           for i in range(len(loop.names))):
        return [], []
    branches = loop.transition.children()
    if (syntax.updates and len(syntax.updates) != len(branches)
            or not all(z3.is_and(b) and b.num_args() for b in branches)):
        return [], []
    try:
        active = _arms(loop.guard, loop.state)
        if len(active) != 1:
            return [], []
        guards = [[active[0] + g for g in _arms(b.arg(0), loop.state)] for b in branches]
    except _Unsupported:
        return [], []
    solver = z3.Solver()
    solver.add(loop.precondition)
    if budget.check(solver, "generation") != z3.sat:
        return [], []
    model = solver.model()
    point = tuple(model.eval(x, model_completion=True).as_long() for x in loop.state)
    solver.add(z3.Or(*(x != v for x, v in zip(loop.state, point))))
    if budget.check(solver, "generation") != z3.unsat:
        return [], []
    pool, phases = _trace(loop, point, guards, budget)
    if pool:
        kind = "quadratic" if any(p["degree"] == 2 for p in phases) else "affine"
        return pool, [dict(kind=kind, phases=phases)]
    return _feedback(loop, point, guards, budget)


class QuadraticGuide(ClauseGuide):
    max_rounds = MAX_ROUNDS
    generation_ms = GENERATION_MS
    required = (StrideInvariant, Predicate)
    missing = "no coupled clauses"

    def generate(self, loop, budget):
        return proposals(loop, budget)
