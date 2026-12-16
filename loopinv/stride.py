"""Phase summaries for non-unit and relative strides, including boundary resets."""

from __future__ import annotations

from dataclasses import dataclass, replace
from math import gcd

import z3

from .congruence import Congruence
from .ice import Predicate, dot
from .periodic import _affine
from .piecewise import ClauseGuide

MAX_BRANCHES = 6
MAX_ARMS = 12
MAX_CELLS = 16
MAX_ATOMS = 48
GENERATION_MS = 350
Cell = tuple[Predicate | Congruence, ...]


class _Unsupported(Exception):
    """Abandon the whole proposal on an unsupported operation or size limit."""


@dataclass(frozen=True)
class StrideInvariant:
    cells: tuple[Cell, ...]

    def encode(self, state):
        return z3.Or(*(_formula(c, state) for c in self.cells))

    def holds(self, point):
        return any(all(p.holds(point) for p in c) for c in self.cells)

    def display(self, names):
        parts = [" and ".join(p.display(names) for p in c) or "True" for c in self.cells]
        return "(" + " or ".join(f"({part})" for part in parts) + ")"


def _formula(cell, state):
    return z3.And(*(p.encode(state) for p in cell))


def _neg(vector):
    return tuple(-x for x in vector)


def _complement(p):
    return Predicate(_neg(p.coefficients), -p.bound-1)


def _comparison(expr, state, negated):
    """Integer bounds for floor(f/d) compared with g, with positive literal d."""
    if expr.num_args() != 2:
        raise _Unsupported
    left, right = expr.children()
    lt, le, gt, ge = z3.is_lt(expr), z3.is_le(expr), z3.is_gt(expr), z3.is_ge(expr)
    if right.decl().kind() == z3.Z3_OP_IDIV:
        left, right, lt, le, gt, ge = right, left, gt, ge, lt, le
    divisor = 1
    if left.decl().kind() == z3.Z3_OP_IDIV:
        left, d = left.children()
        if not z3.is_int_value(d) or d.as_long() <= 0:
            raise _Unsupported
        divisor = d.as_long()
    if not z3.is_int(left) or not z3.is_int(right):
        raise _Unsupported
    lhs, rhs = _affine(z3.simplify(left), state), _affine(z3.simplify(right), state)
    if lhs is None or rhs is None:
        raise _Unsupported
    term = lhs.add(rhs.scale(-divisor))
    # floor(f/d) == g iff 0 <= f - d*g <= d-1, even at negative f.
    upper = Predicate(term.coefficients, divisor-1-term.constant)
    lower = Predicate(_neg(term.coefficients), term.constant)
    if z3.is_eq(expr) or z3.is_distinct(expr):
        if negated != z3.is_distinct(expr):
            return [(_complement(lower),), (_complement(upper),)]
        return [(lower, upper)]
    if not (lt or le or gt or ge):
        raise _Unsupported
    bound = upper if le or gt else lower
    return [(_complement(bound) if negated != (lt or gt) else bound,)]


def _arms(expr, state, negated=False):
    """Split nonconvex guards (including !=) into convex integer arms."""
    if z3.is_true(expr) or z3.is_false(expr):
        return [()] if z3.is_true(expr) != negated else []
    if z3.is_not(expr):
        return _arms(expr.arg(0), state, not negated)
    if not (z3.is_and(expr) or z3.is_or(expr)):
        return _comparison(expr, state, negated)
    conjunction = z3.is_and(expr) != negated
    result = [()] if conjunction else []
    for child in expr.children():
        other = _arms(child, state, negated)
        result = [a+b for a in result for b in other] if conjunction else result + other
        if len(result) > MAX_ARMS:
            raise _Unsupported
    return result


def _compact(atoms):
    """Tighten parallel integer bounds and recognize equalities at crossings."""
    limits, modular = {}, {}
    for atom in atoms:
        if isinstance(atom, Congruence):
            modular[atom] = None
            continue
        coeff, rhs = atom.coefficients, atom.bound
        g = gcd(*coeff)
        if not g:
            if rhs < 0 or (atom.equality and rhs):
                raise _Unsupported
            continue
        if atom.equality and rhs % g:
            raise _Unsupported
        coeff, rhs = tuple(x//g for x in coeff), rhs//g
        limits[coeff] = min(rhs, limits.get(coeff, rhs))
        if atom.equality:
            opposite = _neg(coeff)
            limits[opposite] = min(-rhs, limits.get(opposite, -rhs))
    # Before eliminating the next step count, reduce bounds by their known
    # residues. E.g. -8 <= t <= -6 and t = 1 (mod 3) forces t = -8.
    for coeff, limit in limits.items():
        for atom in modular:
            m = atom.modulus
            for sign in (1, -1):
                if all((a-sign*b) % m == 0 for a, b in zip(coeff, atom.coefficients)):
                    limit -= (limit-sign*atom.residue) % m
                    break
        limits[coeff] = limit
    result = []
    for coeff, rhs in limits.items():
        opposite = limits.get(_neg(coeff))
        if opposite is not None and rhs < -opposite:
            raise _Unsupported
        equality = opposite == -rhs
        if not equality or coeff > _neg(coeff):
            result.append(Predicate(coeff, rhs, equality))
    if len(result) + len(modular) > MAX_ATOMS:
        raise _Unsupported
    return tuple(result) + tuple(modular)


def _eliminate(atoms, index):
    """Project out one coordinate, leaving its zero column for reuse by a reset.

    Use an equality pivot and retain its divisibility condition if possible.
    Otherwise pair lower and upper bounds (Fourier-Motzkin). Relaxing integrality
    in that case only widens the proposed region. The teacher checks closure.
    """
    free, dependent, modular = [], [], []
    for a in atoms:
        k = a.coefficients[index]
        if not k:
            free.append(a)
        elif isinstance(a, Congruence):
            # The step need not be known to preserve a common divisor.
            m = gcd(k, a.modulus)
            rest = tuple(0 if i == index else x for i, x in enumerate(a.coefficients))
            if m > 1 and any(x % m for x in rest):
                modular.append(Congruence(rest, m, a.residue))
        else:
            dependent.append(a)

    def cancel(a, scale, b, factor, equality=False):
        coeff = tuple(scale*x + factor*y for x, y in zip(a.coefficients, b.coefficients))
        return Predicate(coeff, scale*a.bound + factor*b.bound, equality)

    pivot = next((a for a in dependent if a.equality), None)
    if pivot:
        k = pivot.coefficients[index]
        m = abs(k)
        if m > 1 and any(x % m for x in pivot.coefficients):
            modular.append(Congruence(pivot.coefficients, m, pivot.bound))
        for a in dependent:
            if a != pivot:
                factor = -a.coefficients[index] * (1 if k > 0 else -1)
                free.append(cancel(a, m, pivot, factor, a.equality))
    else:
        for a in dependent:
            if a.coefficients[index] > 0:
                for b in dependent:
                    if b.coefficients[index] < 0:
                        free.append(cancel(a, -b.coefficients[index], b, a.coefficients[index]))
    return _compact(free + modular)


def _shift(atom, step):
    distance = dot(atom.coefficients, step)
    if isinstance(atom, Congruence):
        return replace(atom, residue=atom.residue + distance)
    return replace(atom, bound=atom.bound + distance)


def _translate(entry, guard, step):
    # At the final head s, the first source is s-k*step, the last is s-step.
    # The arm is convex, so these endpoints suffice for all intermediate tests.
    rows = [replace(a, coefficients=a.coefficients + (-dot(a.coefficients, step),)) for a in entry]
    rows.append(Predicate((0,)*len(step) + (-1,), -1))
    image = _eliminate(rows, len(step))
    result = [replace(a, coefficients=a.coefficients[:-1]) for a in image]
    return _compact(result + [_shift(a, step) for a in guard])


def _reset(entry, step, resets):
    # Project away old reset values, translate the other coordinates, then
    # install constants simultaneously. A reset is always a single real step.
    for i in resets:
        entry = _eliminate(entry, i)
    result = [_shift(p, step) for p in entry]
    for i in resets:
        unit = tuple(int(i == j) for j in range(len(step)))
        result.append(Predicate(unit, step[i], equality=True))
    return _compact(result)


def _depends_on(expr, variables):
    return expr.get_id() in variables or any(_depends_on(c, variables) for c in expr.children())


def _actions(loop):
    width = len(loop.names)
    guards = loop.transition.children()
    if len(guards) != len(loop.syntax.updates) or not all(z3.is_and(g) for g in guards):
        raise _Unsupported
    # A branch that only tests parameters never switches. Skip before building
    # auxiliary Z3 expressions, which can perturb subsequent ICE model choices.
    units = [tuple(int(i == j) for j in range(width)) for i in range(width)]
    changing = {x.get_id() for i, x in enumerate(loop.state)
                if any(u[i].coefficients != units[i] or u[i].constant for u in loop.syntax.updates)}
    if not any(_depends_on(g.arg(0), changing) for g in guards):
        return []
    actions, interesting = [], False
    for number, (branch, updates) in enumerate(zip(guards, loop.syntax.updates), 1):
        step = tuple(u.constant for u in updates)
        resets = tuple(i for i, u in enumerate(updates) if not any(u.coefficients))
        for i, u in enumerate(updates):
            if i not in resets and u.coefficients != units[i]:
                raise _Unsupported
        for guard in _arms(branch.arg(0), loop.state):
            if any(sum(bool(x) for x in a.coefficients) > 1 or abs(dot(a.coefficients, step)) > 1
                   for a in guard):
                interesting = True
            actions.append((number, guard, step, resets))
            if len(actions) > MAX_ARMS:
                raise _Unsupported
    return actions if interesting else []


def _summarize(loop, budget):
    actions = _actions(loop)
    if not actions:
        return [], []
    entries = _arms(loop.precondition, loop.state)
    active = _arms(loop.guard, loop.state)
    if len(entries) != 1 or len(active) != 1:
        return [], []
    cells = [_compact(entries[0])]
    formulas = [_formula(cells[0], loop.state)]
    arms = [(_formula(guard + active[0], loop.state), guard + active[0]) for _, guard, _, _ in actions]
    edges, origins = [], [None]
    # Each new cell is the entry for subsequent arms. No iteration unrolling.
    for source, cell in enumerate(cells):
        solver = z3.Solver()
        solver.add(formulas[source])
        for index, (number, _, step, resets) in enumerate(actions):
            if index == origins[source] and not resets:
                continue
            condition, guard = arms[index]
            solver.push()
            solver.add(condition)
            possible = budget.check(solver, "generation") == z3.sat
            solver.pop()
            if not possible:
                continue
            entry = _compact(cell + guard)
            result = _reset(entry, step, resets) if resets else _translate(entry, guard, step)
            if result in cells:
                continue
            formula = _formula(result, loop.state)
            coverage = z3.Solver()
            coverage.add(formula, z3.Not(z3.Or(*formulas)))
            if budget.check(coverage, "generation") == z3.unsat:
                continue
            if len(cells) >= MAX_CELLS:
                raise _Unsupported
            edges.append(dict(source=source, target=len(cells), branch=number,
                              delta=list(step), reset=[loop.names[i] for i in resets],
                              residues=[p.display(loop.names) for p in result if isinstance(p, Congruence)]))
            cells.append(result)
            formulas.append(formula)
            origins.append(index)
    return ([StrideInvariant(tuple(cells))], edges) if edges else ([], [])


def proposals(loop, budget):
    if not loop.syntax or not 2 <= len(loop.syntax.updates) <= MAX_BRANCHES:
        return [], []
    try:
        return _summarize(loop, budget)
    except _Unsupported:
        return [], []


class StrideGuide(ClauseGuide):
    # Only the union, never one independent arm, is a proposed invariant.
    max_rounds = 1
    generation_ms = GENERATION_MS
    required = StrideInvariant
    missing = "no stride summary"

    def generate(self, loop, budget):
        return proposals(loop, budget)
