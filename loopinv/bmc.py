"""Incremental bounded model checking with one solver and exact-depth exit goals."""

from __future__ import annotations

from dataclasses import dataclass
from time import monotonic

import z3

from .ice import Budget, SearchStopped
from .model import Loop
from .trace import State, certify


class Unrolling:
    """Maintain one prefix. The exit goal is scoped to the current depth."""

    def __init__(self, loop: Loop):
        self.loop = loop
        self.states = [loop.state]
        self.solver = z3.Solver()
        self.solver.add(loop.precondition)
        self.bad = z3.And(loop.exit_condition, z3.Not(loop.postcondition))
        self.last_unsat = -1

    def extend(self) -> None:
        loop = self.loop
        after = tuple(z3.FreshInt("trace") for _ in loop.names)
        self.solver.add(z3.substitute(z3.And(loop.guard, loop.transition),
                                      *zip(loop.state + loop.next_state, self.states[-1] + after)))
        self.states.append(after)

    def search(self, max_depth: int, budget: Budget, phase: str = "verification") -> list[State] | None:
        for depth in range(max_depth + 1):
            if depth:
                self.extend()
            self.solver.push()
            try:
                self.solver.add(z3.substitute(self.bad, *zip(self.loop.state, self.states[-1])))
                if budget.check(self.solver, phase) == z3.sat:
                    model = self.solver.model()
                    return [tuple(model.eval(x, model_completion=True).as_long() for x in state)
                            for state in self.states]
                self.last_unsat = depth
            finally:
                self.solver.pop()
        return None


@dataclass
class BmcResult:
    status: str
    reason: str
    trace: dict | None
    last_unsat: int
    queries: dict[str, int]
    elapsed_ms: float
    replay_ms: float


def check(loop: Loop, max_depth: int = 100, timeout_ms: int = 10000) -> BmcResult:
    if max_depth < 0 or timeout_ms <= 0:
        raise ValueError("max_depth must be nonnegative and timeout_ms must be positive")
    budget = Budget(timeout_ms)
    search = Unrolling(loop)
    trace = None
    replay_ms = 0.0
    try:
        points = search.search(max_depth, budget)
        budget.remaining_ms()
        reason = "depth bound exhausted"
        if points is not None:
            started = monotonic()
            try:
                trace = certify(loop, points, "bmc", budget)
            finally:
                replay_ms = (monotonic() - started) * 1000
            reason = "verified shortest error trace"
    except (SearchStopped, ValueError) as exc:
        reason = str(exc)
    return BmcResult("VIOLATED" if trace is not None else "UNKNOWN", reason, trace, search.last_unsat,
                     budget.queries, (monotonic() - budget.started) * 1000, replay_ms)
