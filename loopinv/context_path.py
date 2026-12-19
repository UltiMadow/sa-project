"""Validate a historical sequence of Boolean regions on the original CHC loop."""

from __future__ import annotations

import z3

from .bmc import Unrolling
from .ice import Budget, SearchStopped
from .provenance import History
from .trace import _holds, certify


def validate_samples(history: History, budget: Budget):
    """An admission must be a fact or a real edge. This alone cannot join edges."""
    loop = history.loop
    variables = loop.state + loop.next_state
    step = z3.And(loop.guard, loop.transition)
    for item in history.events:
        budget.remaining_ms()
        if item.source is None:
            ok = _holds(loop.precondition, loop.state, item.point, budget)
        else:
            ok = _holds(step, variables, item.source+item.point, budget)
        if not ok:
            raise ValueError(f"invalid local witness at event {item.number}")
    bad = z3.And(loop.exit_condition, z3.Not(loop.postcondition))
    if not _holds(bad, loop.state, history.bad, budget):
        raise ValueError("invalid bad state")


def _possible(solver, budget, constraints):
    solver.push()
    try:
        solver.add(*constraints)
        return budget.check(solver, "verification") == z3.sat
    finally:
        solver.pop()


def _explain(solver, budget, frame, demand, bits):
    """Find one deletion-minimal cube inconsistent with the satisfiable prefix.

    The order is deterministic. Prefer to drop context bits and high indices.
    This is not a minimum-cardinality guarantee and is relative to the prefix.
    """
    fixed = {i: x == n for i,(x,n) in enumerate(zip(frame, demand, strict=True))}
    if _possible(solver, budget, fixed.values()):
        return None
    for i in sorted(fixed, key=lambda k:(k in bits, k), reverse=True):
        if not _possible(solver, budget, [v for j,v in fixed.items() if j != i]):
            del fixed[i]
    return [[i, demand[i]] for i in fixed]


def _check(program, history, budget):
    path, bank = history.path(), history.bank
    loop = program.loop
    validate_samples(history, budget)
    search = Unrolling(loop)
    loss, cube = None, None
    for i, link in enumerate(path):
        budget.remaining_ms()
        if i:
            search.extend()
        frame = search.states[-1]
        item = link.version
        region = bank._encode(0, item.key, item.levels)
        search.solver.add(z3.substitute(region, *zip(loop.state, frame, strict=True)))
        if budget.check(search.solver, "verification") == z3.unsat:
            # Adding further conjuncts cannot repair an infeasible prefix.
            return dict(result="spurious", blocked="step", blocked_at=i, loss=loss, cube=cube)
        if loss is None:
            cube = _explain(search.solver, budget, frame, link.demand, bank.bits)
            if cube is not None:
                loss = i
    points = search.probe(budget)
    if points is None:
        return dict(result="spurious", blocked="exit", blocked_at=len(path)-1, loss=loss, cube=cube)
    # A feasible abstract path can use different states and branches from
    # those sampled. Ground the model, then replay the unprojected clauses.
    trace = certify(loop, points, "context-path", budget)
    program.check_trace(trace, budget)
    return dict(result="feasible", trace=trace, loss=loss, cube=cube)


def check_path(program, log, budget=None):
    """Check one path, never derive an invariant or decide safety from UNSAT."""
    budget = budget or Budget(10_000)
    try:
        budget.remaining_ms()
        history = History(program.loop, log)
        result = _check(program, history, budget)
        budget.remaining_ms()
        return result
    except (SearchStopped, z3.Z3Exception) as exc:
        return dict(result="unknown", reason=str(exc)[:180])
