"""Candidate representation, shared solver budget and conjunctive ICE learning."""

from __future__ import annotations

import math
from dataclasses import dataclass
from time import monotonic
from typing import Sequence

import z3

from .congruence import Congruence
from .model import Linear


def dot(left: tuple[int, ...], right: tuple[int, ...]) -> int:
    return sum(a * b for a, b in zip(left, right))


@dataclass(frozen=True, order=True)
class Predicate:
    coefficients: tuple[int, ...]
    bound: int
    equality: bool = False
    negated: bool = False

    def encode(self, state: Sequence[z3.ArithRef]) -> z3.BoolRef:
        term = Linear(self.coefficients).encode(state)
        comparison = term == self.bound if self.equality else term <= self.bound
        return z3.Not(comparison) if self.negated else comparison

    def holds(self, state: tuple[int, ...]) -> bool:
        value = dot(self.coefficients, state)
        comparison = value == self.bound if self.equality else value <= self.bound
        return not comparison if self.negated else comparison

    def display(self, names: tuple[str, ...]) -> str:
        operator = "==" if self.equality else "<="
        comparison = f"{Linear(self.coefficients).display(names)} {operator} {self.bound}"
        return f"not ({comparison})" if self.negated else comparison


@dataclass(frozen=True)
class Disjunction:
    left: Predicate
    right: Predicate | Congruence | Disjunction

    def encode(self, state: Sequence[z3.ArithRef]) -> z3.BoolRef:
        return z3.Or(self.left.encode(state), self.right.encode(state))

    def holds(self, state: tuple[int, ...]) -> bool:
        return self.left.holds(state) or self.right.holds(state)

    def display(self, names: tuple[str, ...]) -> str:
        return f"({self.left.display(names)} or {self.right.display(names)})"


Candidate = Predicate | Disjunction | Congruence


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


@dataclass(frozen=True)
class Counterexample:
    phase: str
    state: tuple[int, ...]
    next_state: tuple[int, ...] | None = None


class IceSearch:
    def __init__(self, pool: list[Candidate], *, budget: Budget | None = None) -> None:
        self.pool = pool
        self.budget = budget
        self.choices = []
        for index in range(len(pool)):
            if budget and index % 256 == 0:
                budget.remaining_ms()
            self.choices.append(z3.Bool(f"select_{index}"))
        self.reset_optimizer()

    def reset_optimizer(self) -> None:
        # On wide CHCs the quadratic predicate pool can exhaust a short budget
        # during Python-side encoding, before Z3 receives its first timeout.
        self.optimizer = z3.Optimize()
        costs = []
        for index, choice in enumerate(self.choices):
            if self.budget and index % 256 == 0:
                self.budget.remaining_ms()
            costs.append(z3.If(choice, 1, 0))
        self.optimizer.minimize(z3.Sum(costs))

    def select(self, budget: Budget) -> tuple[Candidate, ...] | None:
        if budget.check(self.optimizer, "selection") == z3.unsat:
            return None
        return self.decode(self.optimizer.model())

    def decode(self, model: z3.ModelRef) -> tuple[Candidate, ...]:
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
