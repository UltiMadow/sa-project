"""Propagate affine values across guard thresholds and filter the clauses with ICE."""

from __future__ import annotations

from dataclasses import dataclass
from time import monotonic

import z3

from .ice import Budget, Predicate, SearchStopped, dot
from .masks import viable_mask
from .model import ExpressionParser, Linear
from .routing import rejection_table, rejects
from .trace import TraceFound

MAX_PHASES = 12
MAX_BRANCHES = 16
MAX_ROUNDS = 8
GENERATION_MS = 250


def _sub(lhs, rhs):
    return lhs.add(rhs.scale(-1))


def _value(term, point):
    return dot(term.coefficients, point) + term.constant


@dataclass(frozen=True)
class SegmentEquality:
    """The value at the upper boundary is the input to the next phase."""
    clock: Linear
    low: Linear
    high: Linear | None
    index: int
    rhs: Linear

    def holds(self, point):
        t = _value(self.clock, point)
        return (t < _value(self.low, point)
                or self.high is not None and t > _value(self.high, point)
                or point[self.index] == _value(self.rhs, point))

    def encode(self, state):
        t = self.clock.encode(state)
        terms = [t < self.low.encode(state)]
        if self.high is not None:
            terms.append(t > self.high.encode(state))
        return z3.Or(*terms, state[self.index] == self.rhs.encode(state))

    def display(self, names):
        t = self.clock.display(names)
        terms = [f"{t} < {self.low.display(names)}"]
        if self.high is not None:
            terms.append(f"{t} > {self.high.display(names)}")
        terms.append(f"{names[self.index]} == {self.rhs.display(names)}")
        return "(" + " or ".join(terms) + ")"


def _readonly(term, fixed):
    return all(i in fixed or not c for i, c in enumerate(term.coefficients))


def _initial_values(parser, syntax, fixed, units):
    # These are proposals only. Disjunctive entries can invalidate a guessed value.
    values = {}
    for term, op in parser.comparisons(syntax.entry):
        if op != "==":
            continue
        for i, c in enumerate(term.coefficients):
            if abs(c) == 1 and i not in fixed:
                rest = _sub(term, units[i].scale(c))
                if _readonly(rest, fixed):
                    values.setdefault(i, rest.scale(-c))
    return values


def _thresholds(comparisons, index, sign, fixed, units, tracks):
    """Return the first integer on each new side of a comparison, in clock order."""
    one = Linear((0,)*len(units), 1)
    for term, op in comparisons:
        for j, rhs in tracks.items():
            term = term.add(_sub(rhs, units[j]).scale(term.coefficients[j]))
        c = term.coefficients[index]
        rest = _sub(term, units[index].scale(c))
        if not c or not _readonly(rest, fixed):
            continue
        # k*t + rest <= 0. Parameter coefficients must be divisible by k.
        k = sign*c
        if any(a % k for a in rest.coefficients):
            continue
        coeff = tuple(-a//k for a in rest.coefficients)
        floor = (-rest.constant)//k
        if op == "<=":
            # For k>0 the first false position is floor(-rest/k)+1.
            # For k<0 the first true position is ceil(-rest/k).
            yield Linear(coeff, floor+1 if k > 0 else -(rest.constant//k))
        elif rest.constant % k == 0:
            point = Linear(coeff, floor)
            yield point
            yield point.add(one)


class _Partition:
    def __init__(self, loop, budget, index, sign, units, fixed, comparisons, support):
        self.loop, self.budget = loop, budget
        self.index, self.sign = index, sign
        self.units, self.fixed = units, fixed
        self.comparisons = comparisons
        self.clock = units[index].scale(sign)
        self.params = [p.encode(loop.state) for p in support]
        self.order = {}
        self.one = Linear((0,)*len(units), 1)

    def le(self, left, right):
        if left.coefficients == right.coefficients:
            return left.constant <= right.constant
        key = (left, right)
        if key not in self.order:
            solver = z3.Solver()
            solver.add(*self.params, left.encode(self.loop.state) > right.encode(self.loop.state))
            self.order[key] = self.budget.check(solver, "generation") == z3.unsat
        return self.order[key]

    def next_cut(self, low, high, tracks):
        candidates = _thresholds(self.comparisons, self.index, self.sign, self.fixed, self.units, tracks)
        for point in dict.fromkeys(candidates):
            self.budget.remaining_ms()
            if self.le(point, low) or not self.le(low, point):
                continue
            if high is None or self.le(point, high) and not self.le(high, point):
                high = point
        return high

    def active(self, low, high, tracks):
        """Query the original guards. Incompatible branches must not be averaged."""
        loop = self.loop
        t = self.clock.encode(loop.state)
        solver = z3.Solver()
        solver.add(*self.params, loop.guard, t >= low.encode(loop.state))
        if high is not None:
            solver.add(t < high.encode(loop.state))
        for j, rhs in tracks.items():
            solver.add(loop.state[j] == rhs.encode(loop.state))
        active = []
        for branch, update in zip(loop.transition.children(), loop.syntax.updates, strict=True):
            solver.push()
            solver.add(branch)
            if self.budget.check(solver, "generation") == z3.sat:
                active.append(update)
            solver.pop()
        return active

    def phase(self, low, high, values):
        # A known trajectory can turn a guard on another variable into a new cut.
        tracks, resets = {}, {}
        while True:
            previous = len(tracks)
            active = self.active(low, high, tracks)
            if not active:
                break
            for j, unit in enumerate(self.units):
                if j == self.index or j in self.fixed or j in tracks:
                    continue
                actions = {u[j] for u in active}
                if len(actions) != 1:
                    continue
                action = actions.pop()
                if action.coefficients == unit.coefficients and j in values:
                    tracks[j] = values[j].add(_sub(self.clock, low).scale(action.constant))
                elif _readonly(action, self.fixed):
                    if values.get(j) == action:
                        tracks[j] = action
                    else:
                        resets[j] = action
            if len(tracks) == previous:
                break
            high = self.next_cut(low, high, tracks)
            if len(tracks) + len(resets) == len(self.units)-len(self.fixed)-1:
                break
        clauses, after = [], {}
        for j, rhs in tracks.items():
            clauses.append(SegmentEquality(self.clock, low, high, j, rhs))
            if high is not None:
                rate = rhs.coefficients[self.index]*self.sign
                after[j] = rhs.add(_sub(high, self.clock).scale(rate))
        for j, reset in resets.items():
            # A reset at t first constrains the state at t+1. Entry may be arbitrary.
            if j in values:
                clauses.append(SegmentEquality(self.clock, low, low, j, values[j]))
            clauses.append(SegmentEquality(self.clock, low.add(self.one), high, j, reset))
            after[j] = reset
        return high, after, clauses

    def build(self, values):
        origin = values[self.index].scale(self.sign)
        low = origin
        high = self.next_cut(low, None, {})
        if high is None:
            return [], []
        cuts, by_target = [], {}
        for _ in range(MAX_PHASES):
            self.budget.remaining_ms()
            high, values, clauses = self.phase(low, high, values)
            for c in clauses:
                group = by_target.setdefault(c.index, [])
                if group and group[-1].high == c.low and group[-1].rhs == c.rhs:
                    old = group.pop()
                    c = SegmentEquality(c.clock, old.low, c.high, c.index, c.rhs)
                group.append(c)
            if high is None:
                break
            cuts.append(high)
            low = high
            high = self.next_cut(low, None, {})
        else:
            return [], []
        clauses = [c for group in by_target.values() for c in group]
        if not clauses:
            return [], []
        lower = _sub(origin, self.clock)
        bounds = [Predicate(lower.coefficients, -lower.constant)]
        for guard in self.loop.guard_bounds:
            rate = guard.coefficients[self.index]*self.sign
            if rate > 0 and _readonly(_sub(guard, self.clock.scale(rate)), self.fixed):
                bounds.append(Predicate(guard.coefficients, rate-guard.constant))
        return bounds + clauses, cuts


def proposals(loop, budget):
    syntax = loop.syntax
    if not syntax or not 2 <= len(syntax.updates) <= MAX_BRANCHES:
        return [], []
    parser = ExpressionParser(loop.names)
    units = tuple(parser.variables.values())
    fixed = {i for i, unit in enumerate(units) if all(u[i] == unit for u in syntax.updates)}
    values = _initial_values(parser, syntax, fixed, units)
    support = [Predicate(b.coefficients, -b.constant) for b in parser.bounds(syntax.entry)
               if _readonly(b, fixed) and any(b.coefficients)]
    conditions = syntax.conditions[-len(syntax.updates):]
    comparisons = tuple(dict.fromkeys(c for expr in conditions for c in parser.comparisons(expr)))
    pool, partitions = [], []
    for index in values:
        budget.remaining_ms()
        sign = syntax.updates[0][index].constant
        if abs(sign) != 1 or not all(u[index] == syntax.updates[0][index] for u in syntax.updates):
            continue
        if syntax.updates[0][index].coefficients != units[index].coefficients:
            continue
        if not any(term.coefficients[index] for term, _ in comparisons):
            continue
        partition = _Partition(loop, budget, index, sign, units, fixed, comparisons, support)
        clauses, cuts = partition.build(values)
        if clauses:
            pool.extend(clauses)
            partitions.append(dict(clock=partition.clock.display(loop.names),
                                   cuts=[c.display(loop.names) for c in cuts]))
    return (list(dict.fromkeys(support + pool)) if pool else []), partitions


class ClauseGuide:
    """Try a bounded strongest conjunction; every failed candidate feeds ordinary ICE."""

    def __init__(self):
        self.pool = None
        self.stats = dict(partitions=[], clauses=[], sizes=[], selected=[], generation_queries=0,
                          elapsed_ms=0.0, stop="", proved=False)
        self.selected = False

    def probe(self, search, budget):
        self.selected = False
        stats = self.stats
        if stats["stop"] or len(search.history) < 2:
            return None
        if len(stats["sizes"]) >= self.max_rounds:
            stats["stop"] = "round cap"
            return None
        start = monotonic()
        before = budget.queries["generation"]
        try:
            if self.pool is None:
                child = Budget(min(self.generation_ms, budget.remaining_ms()//4))
                child.deadline = min(child.deadline, budget.deadline)
                child.queries = budget.queries
                self.pool, stats["partitions"] = self.generate(search.loop, child)
                stats["clauses"] = [c.display(search.loop.names) for c in self.pool]
            if not self.pool:
                stats["stop"] = "no partition"
                return None
            rows = rejection_table(search.history, lambda p: rejects(self.pool, p), budget)
            mask = viable_mask((1 << len(self.pool))-1, *rows, budget)
            if not mask:
                stats["stop"] = "no separator"
                return None
            indices = [j for j in range(len(self.pool)) if mask & (1 << j)]
            candidate = tuple(self.pool[j] for j in indices)
            if not any(isinstance(c, self.required) for c in candidate):
                stats["stop"] = self.missing
                return None
            stats["selected"] = indices
            stats["sizes"].append(len(candidate))
            self.selected = True
            return candidate
        except TraceFound as witness:
            stats["stop"] = witness.source
            raise
        except SearchStopped as stop:
            stats["stop"] = str(stop)
            return None
        finally:
            stats["generation_queries"] += budget.queries["generation"] - before
            stats["elapsed_ms"] = round(stats["elapsed_ms"] + (monotonic()-start)*1000, 3)


class PiecewiseGuide(ClauseGuide):
    max_rounds = MAX_ROUNDS
    generation_ms = GENERATION_MS
    required = SegmentEquality
    missing = "no segment equalities"

    def generate(self, loop, budget):
        return proposals(loop, budget)
