"""Z3 Spacer safety baseline for the same integer transition system."""

from __future__ import annotations

import math
from dataclasses import dataclass
from time import monotonic

import z3

from .model import Loop


@dataclass(frozen=True)
class SpacerResult:
    status: str
    reason: str
    elapsed_ms: float


def check_safety(loop: Loop, timeout_ms: int = 10000) -> SpacerResult:
    if timeout_ms <= 0:
        raise ValueError("timeout_ms must be positive")
    start = monotonic()

    def result(status: str, reason: str) -> SpacerResult:
        return SpacerResult(status, reason, (monotonic() - start) * 1000)

    checker = z3.Fixedpoint()
    reachable = z3.Function("spacer_reachable", *([z3.IntSort()] * len(loop.names)), z3.BoolSort())
    bad = z3.Function("spacer_bad_exit", z3.BoolSort())
    checker.register_relation(reachable, bad)
    checker.declare_var(*(loop.state + loop.next_state))
    checker.rule(reachable(*loop.state), loop.precondition)
    checker.rule(reachable(*loop.next_state), [reachable(*loop.state), loop.guard, loop.transition])
    checker.rule(bad(), [reachable(*loop.state), loop.exit_condition, z3.Not(loop.postcondition)])

    remaining = timeout_ms - (monotonic() - start) * 1000
    if remaining <= 0:
        return result("UNKNOWN", "time budget exhausted")
    checker.set(engine="spacer", timeout=math.ceil(remaining))
    try:
        answer = checker.query(bad())
    except z3.Z3Exception as error:
        if "canceled" not in str(error).lower() and "timeout" not in str(error).lower():
            raise
        return result("UNKNOWN", "Spacer query timed out")
    if answer == z3.unsat:
        return result("PROVED", "bad exit is unreachable")
    if answer == z3.sat:
        return result("VIOLATED", "bad exit is reachable")
    return result("UNKNOWN", f"Spacer returned unknown ({checker.reason_unknown()})")
