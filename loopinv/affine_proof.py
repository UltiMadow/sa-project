"""Offline checks for an already-proved conjunction from the affine ICE trial."""

from __future__ import annotations

import z3

from .challenge import verify_proof
from .congruence import InvariantParser
from .model import Loop


def explain(loop: Loop, invariant: str, evidence: list) -> dict:
    """Explain a certificate after timing. Never use an exclusion to prune verification."""
    parser = InvariantParser(loop.names)
    parts = invariant.split(" and ")
    nodes = [parser.parse(t, "affine atom") for t in parts]
    now = [parser.boolean(t, loop.state) for t in nodes]
    later = [parser.boolean(t, loop.next_state) for t in nodes]
    checks = 0

    def query(formula):
        nonlocal checks
        solver = z3.Solver()
        solver.set(timeout=10000)
        solver.add(formula)
        checks += 1
        return solver.check()

    # Only branches feasible without I count as exclusions. Check each branch
    # guard in the original program, including overlapping and nondeterministic arms.
    blocked = []
    conditions = loop.syntax.conditions[1 + int(loop.explicit_exit is not None):]
    for index, condition in enumerate(conditions):
        active = z3.And(loop.guard, parser.boolean(condition, loop.state))
        if query(z3.And(*now, active)) != z3.unsat or query(active) != z3.sat:
            continue
        seen = 0
        for kind, p, q in evidence:
            if kind != "preservation":
                continue
            rhs = loop.syntax.updates[index]
            successor = [sum(a*x for a, x in zip(t.coefficients, p)) + t.constant for t in rhs]
            current = z3.substitute(active, *[(x, z3.IntVal(v)) for x, v in zip(loop.state, p)])
            if tuple(successor) == tuple(q) and z3.is_true(z3.simplify(current)):
                seen += 1
        blocked.append(dict(branch=index + 1, matching_edges=seen))

    # Dropping a conjunct preserves initialization. Greedily try removing each
    # term once, then independently reparse and verify all three obligations.
    kept = list(range(len(parts)))
    for i in reversed(range(len(parts))):
        trial = [j for j in kept if j != i]
        cur = z3.And(*(now[j] for j in trial))
        nxt = z3.And(*(later[j] for j in trial))
        if query(z3.And(cur, z3.Or(z3.And(loop.guard, loop.transition, z3.Not(nxt)),
                                   z3.And(loop.exit_condition, z3.Not(loop.postcondition))))) == z3.unsat:
            kept = trial
    compact = " and ".join(parts[i] for i in kept) or "True"
    checks += len(verify_proof(loop, compact))
    return dict(blocked=blocked, compact=compact, checks=checks)
