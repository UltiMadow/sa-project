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

    def __init__(self, loop: Loop, start: z3.BoolRef | None = None):
        self.loop = loop
        self.states = [loop.state]
        self.solver = z3.Solver(ctx=loop.guard.ctx)
        self.solver.add(loop.precondition if start is None else start)
        self.bad = z3.And(loop.exit_condition, z3.Not(loop.postcondition))
        self.last_unsat = -1

    def extend(self, after=None) -> None:
        loop = self.loop
        if after is None:
            after = tuple(z3.FreshInt("trace", ctx=loop.guard.ctx) for _ in loop.names)
        self.solver.add(z3.substitute(z3.And(loop.guard, loop.transition),
                                      *zip(loop.state + loop.next_state, self.states[-1] + after)))
        self.states.append(after)

    def probe(self, budget: Budget, phase: str = "verification", *,
              target: z3.BoolRef | None = None, deadline: float | None = None,
              final: bool = False) -> list[State] | None:
        """One exact-depth query. UNSAT for a restricted target says nothing about ordinary BMC."""
        # Before a single large check, push() itself can trigger unbounded Z3 preprocessing.
        # For the last query the goal can stay in the solver until it is discarded.
        if not final:
            self.solver.push()
        try:
            goal = self.bad if target is None else target
            self.solver.add(z3.substitute(goal, *zip(self.loop.state, self.states[-1])))
            if budget.check(self.solver, phase, deadline=deadline) != z3.sat:
                return None
            model = self.solver.model()
            if not final:
                return [tuple(model.eval(x, model_completion=True).as_long() for x in state)
                        for state in self.states]
            points = []
            for state in self.states:
                budget.remaining_ms()
                points.append(tuple(x.as_long() if z3.is_int_value(x)
                                    else model.eval(x, model_completion=True).as_long() for x in state))
            return points
        finally:
            if not final:
                self.solver.pop()

    def search(self, max_depth: int, budget: Budget, phase: str = "verification") -> list[State] | None:
        # A cancelled probe already has its frame, but no UNSAT answer.
        # Retry exactly that depth. A bounded successful prefix needs only
        # the next frame. Only search() advances this unrestricted frontier.
        for depth in range(self.last_unsat + 1, max_depth + 1):
            if depth == len(self.states):
                self.extend()
            points = self.probe(budget, phase)
            if points is not None:
                return points
            self.last_unsat = depth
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
