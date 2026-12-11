"""Generate predicates, combine them with ICE, and verify the result with Z3."""

from __future__ import annotations

import math
from dataclasses import dataclass
from fractions import Fraction
from itertools import combinations
from time import monotonic
from typing import Sequence

import z3

from .model import Linear, Loop


MODES = ("fixed", "updates", "guard", "guard-branch")
SEARCHES = ("ice", "enumerate")


def dot(left: tuple[int, ...], right: tuple[int, ...]) -> int:
    return sum(a * b for a, b in zip(left, right))


@dataclass(frozen=True)
class Predicate:
    coefficients: tuple[int, ...]
    bound: int
    equality: bool = False

    def encode(self, state: Sequence[z3.ArithRef]) -> z3.BoolRef:
        term = Linear(self.coefficients).encode(state)
        return term == self.bound if self.equality else term <= self.bound

    def holds(self, state: tuple[int, ...]) -> bool:
        value = dot(self.coefficients, state)
        return value == self.bound if self.equality else value <= self.bound

    def display(self, names: tuple[str, ...]) -> str:
        operator = "==" if self.equality else "<="
        return f"{Linear(self.coefficients).display(names)} {operator} {self.bound}"


class SearchStopped(Exception):
    pass


class Budget:
    def __init__(self, timeout_ms: int) -> None:
        self.started = monotonic()
        self.deadline = self.started + timeout_ms / 1000
        self.queries = {"generation": 0, "selection": 0, "verification": 0}

    def remaining_ms(self, deadline: float | None = None) -> int:
        limit = self.deadline if deadline is None else min(self.deadline, deadline)
        remaining = limit - monotonic()
        if remaining <= 0:
            raise SearchStopped("time budget exhausted")
        return math.ceil(remaining * 1000)

    def check(self, solver: z3.Solver | z3.Optimize, phase: str, *,
              deadline: float | None = None) -> z3.CheckSatResult:
        solver.set(timeout=self.remaining_ms(deadline))
        self.queries[phase] += 1
        answer = solver.check()
        if answer == z3.unknown:
            raise SearchStopped(f"{phase}: Z3 returned unknown ({solver.reason_unknown()})")
        return answer


def state_values(model: z3.ModelRef, state: tuple[z3.ArithRef, ...]) -> tuple[int, ...]:
    return tuple(model.eval(variable, model_completion=True).as_long() for variable in state)


def fixed_predicates(loop: Loop, budget: Budget) -> list[Predicate]:
    width = len(loop.names)
    unit = [tuple(int(index == position) for index in range(width))
            for position in range(width)]
    directions = unit + [tuple(-value for value in vector) for vector in unit]
    directions.extend(tuple(a - b for a, b in zip(left, right))
                      for left in unit for right in unit if left != right)
    # The empty set is also expressible, for an inconsistent precondition.
    predicates = [Predicate((0,) * width, -1)]
    for direction in directions:
        budget.remaining_ms()
        predicates.extend(Predicate(direction, bound) for bound in loop.constants)
    return predicates


def nullspace(rows: list[tuple[int, ...]], width: int) -> list[tuple[int, ...]]:
    """Integer-scaled basis for the rational nullspace of the supplied rows."""
    matrix = [[Fraction(value) for value in row] for row in rows if any(row)]
    pivots = []
    for column in range(width):
        rank = len(pivots)
        pivot = next((index for index in range(rank, len(matrix)) if matrix[index][column]), None)
        if pivot is None:
            continue
        matrix[rank], matrix[pivot] = matrix[pivot], matrix[rank]
        leading = matrix[rank][column]
        matrix[rank] = [value / leading for value in matrix[rank]]
        for index, row in enumerate(matrix):
            if index != rank and row[column]:
                matrix[index] = [a - row[column] * b for a, b in zip(row, matrix[rank])]
        pivots.append(column)

    basis = []
    for free in range(width):
        if free in pivots:
            continue
        vector = [Fraction(0)] * width
        vector[free] = Fraction(1)
        for index, pivot in enumerate(pivots):
            vector[pivot] = -matrix[index][free]
        multiplier = math.lcm(*(value.denominator for value in vector))
        integral = tuple(int(multiplier * value) for value in vector)
        if next(value for value in integral if value) < 0:
            integral = tuple(-value for value in integral)
        basis.append(integral)
    return basis


def update_equalities(loop: Loop, budget: Budget) -> list[Predicate]:
    if loop.deltas is None:
        return []
    solver = z3.Solver()
    solver.add(loop.precondition)
    if budget.check(solver, "generation") == z3.unsat:
        return []
    origin = state_values(solver.model(), loop.state)
    rows = list(loop.deltas)
    while True:
        budget.remaining_ms()
        basis = nullspace(rows, len(loop.state))
        if not basis:
            return []
        equalities = [Predicate(vector, dot(vector, origin), equality=True) for vector in basis]
        solver.push()
        solver.add(z3.Not(z3.And(*(item.encode(loop.state) for item in equalities))))
        if budget.check(solver, "generation") == z3.unsat:
            return equalities
        example = state_values(solver.model(), loop.state)
        solver.pop()
        # This entry difference lies outside the current span, so the rank increases.
        rows.append(tuple(value - start for value, start in zip(example, origin)))


def guard_predicates(loop: Loop, budget: Budget) -> list[Predicate]:
    if loop.deltas is None:
        return []
    candidates = []
    for bound in dict.fromkeys(loop.guard_bounds):
        direction = bound.coefficients
        if not any(direction):
            continue
        limit = -bound.constant + max(dot(direction, delta) for delta in loop.deltas)
        term = Linear(direction).encode(loop.state)
        entry_check = z3.Solver()
        entry_check.add(loop.precondition, term > limit)
        if budget.check(entry_check, "generation") == z3.sat:
            optimizer = z3.Optimize()
            optimizer.add(loop.precondition)
            objective = optimizer.maximize(term)
            if budget.check(optimizer, "generation") == z3.unsat:
                continue
            entry_bound = objective.upper()
            if not z3.is_int_value(entry_bound):
                continue
            limit = max(limit, entry_bound.as_long())
        candidates.append(Predicate(direction, limit))
    return candidates


def branch_guard_predicates(loop: Loop, budget: Budget) -> list[Predicate]:
    """Bound each guard expression over the entry and all guarded successor states."""
    directions = dict.fromkeys(bound.coefficients for bound in loop.guard_bounds
                               if any(bound.coefficients))
    if not directions:
        return []
    # Refinement is optional. Reserve the remainder of the budget for ICE and verification.
    allocation_ms = min(1000, budget.remaining_ms() // 5)
    if allocation_ms == 0:
        return []
    deadline = monotonic() + allocation_ms / 1000

    entry_on_next = z3.substitute(loop.precondition, *zip(loop.state, loop.next_state))
    covered = z3.Or(entry_on_next, z3.And(loop.guard, loop.transition))
    candidates = []
    for direction in directions:
        optimizer = z3.Optimize()
        optimizer.add(covered)
        objective = optimizer.maximize(Linear(direction).encode(loop.next_state))
        try:
            status = budget.check(optimizer, "generation", deadline=deadline)
        except SearchStopped:
            break
        if status == z3.unsat:
            break
        upper = objective.upper()
        if z3.is_int_value(upper):
            candidates.append(Predicate(direction, upper.as_long()))
    return candidates


@dataclass(frozen=True)
class Counterexample:
    phase: str
    state: tuple[int, ...]
    next_state: tuple[int, ...] | None = None


def obligations(loop: Loop, candidate: tuple[Predicate, ...]) -> dict[str, z3.BoolRef]:
    now = z3.And(*(item.encode(loop.state) for item in candidate))
    later = z3.And(*(item.encode(loop.next_state) for item in candidate))
    return {
        "initialization": z3.And(loop.precondition, z3.Not(now)),
        "preservation": z3.And(now, loop.guard, loop.transition, z3.Not(later)),
        "exit": z3.And(now, z3.Not(loop.guard), z3.Not(loop.postcondition)),
    }


def verify(loop: Loop, checks: dict[str, z3.BoolRef], budget: Budget) -> Counterexample | None:
    for phase, formula in checks.items():
        solver = z3.Solver()
        solver.add(formula)
        if budget.check(solver, "verification") == z3.sat:
            model = solver.model()
            before = state_values(model, loop.state)
            after = state_values(model, loop.next_state) if phase == "preservation" else None
            return Counterexample(phase, before, after)
    return None


class IceSearch:
    def __init__(self, pool: list[Predicate]) -> None:
        self.pool = pool
        self.choices = [z3.Bool(f"select_{index}") for index in range(len(pool))]
        self.optimizer = z3.Optimize()
        self.optimizer.minimize(z3.Sum([z3.If(choice, 1, 0) for choice in self.choices]))

    def select(self, budget: Budget) -> tuple[Predicate, ...] | None:
        if budget.check(self.optimizer, "selection") == z3.unsat:
            return None
        model = self.optimizer.model()
        return tuple(item for item, choice in zip(self.pool, self.choices)
                     if z3.is_true(model.eval(choice, model_completion=True)))

    def accept(self, state: tuple[int, ...]) -> z3.BoolRef:
        return z3.And(*(z3.Not(choice) for item, choice in zip(self.pool, self.choices)
                        if not item.holds(state)))

    def refine(self, example: Counterexample) -> None:
        before = self.accept(example.state)
        if example.phase == "initialization":
            self.optimizer.add(before)
        elif example.next_state is not None:
            self.optimizer.add(z3.Implies(before, self.accept(example.next_state)))
        else:
            self.optimizer.add(z3.Not(before))


@dataclass
class Result:
    status: str
    reason: str
    invariant: tuple[Predicate, ...] | None
    checks: dict[str, z3.BoolRef]
    candidate_counts: dict[str, int]
    rounds: int
    queries: dict[str, int]
    elapsed_ms: float


def synthesize(loop: Loop, *, mode: str = "guard", search: str = "ice",
               max_rounds: int = 128, timeout_ms: int = 10000) -> Result:
    if mode not in MODES or search not in SEARCHES:
        raise ValueError("Unsupported synthesis mode or search")
    if max_rounds <= 0 or timeout_ms <= 0:
        raise ValueError("max_rounds and timeout_ms must be positive")

    budget = Budget(timeout_ms)
    counts = {"fixed": 0, "updates": 0, "guard": 0}
    rounds = 0

    def result(reason: str, invariant: tuple[Predicate, ...] | None = None,
               checks: dict[str, z3.BoolRef] | None = None) -> Result:
        return Result("PROVED" if invariant is not None else "UNKNOWN", reason,
                      invariant, {} if checks is None else checks, counts, rounds,
                      budget.queries, (monotonic() - budget.started) * 1000)

    try:
        fixed = fixed_predicates(loop, budget)
        count_before = counts["fixed"] = len(fixed)
        pool = dict.fromkeys(fixed)
        if mode in ("updates", "guard", "guard-branch"):
            pool.update(dict.fromkeys(update_equalities(loop, budget)))
            counts["updates"] = len(pool) - count_before
        if mode in ("guard", "guard-branch"):
            count_before = len(pool)
            pool.update(dict.fromkeys(guard_predicates(loop, budget)))
            counts["guard"] = len(pool) - count_before
        if mode == "guard-branch":
            count_before = len(pool)
            pool.update(dict.fromkeys(branch_guard_predicates(loop, budget)))
            counts["guard-branch"] = len(pool) - count_before

        items = list(pool)
        ice = IceSearch(items) if search == "ice" else None
        enumeration = (candidate for size in range(len(items) + 1)
                       for candidate in combinations(items, size))
        while rounds < max_rounds:
            candidate = ice.select(budget) if ice is not None else next(enumeration, None)
            if candidate is None:
                return result("candidate space exhausted")
            rounds += 1
            checks = obligations(loop, candidate)
            example = verify(loop, checks, budget)
            if example is None:
                return result("all three verification conditions are unsatisfiable", candidate, checks)
            if ice is not None:
                ice.refine(example)
        return result("candidate round budget exhausted")
    except SearchStopped as stop:
        return result(str(stop))
