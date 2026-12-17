"""Append-only ICE mask closure and incremental verification for long guard searches."""

from __future__ import annotations

import z3

from .guarded import GuardedSearch, repair
from .ice import Counterexample
from .masks import viable_mask
from .synthesis import state_values


class GrowingSearch(GuardedSearch):
    """An observation only appends points, so surviving columns can only shrink."""

    def __init__(self, *args):
        super().__init__(*args)
        self.frontiers = {}
        self.conflicts = []

    def fit(self, size, budget):
        budget.remaining_ms()
        live, p, n, e = self.frontiers.get(size, ((1 << size)-1, 0, 0, 0))
        if live is None:
            return None
        # The previous fixed point already satisfies earlier positive points.
        # If any column disappears, even old implications may fire again.
        if (any(m & live for m in self.positives[p:]) or
                any(not a & live and b & live for a, b in self.edges[e:])):
            live = viable_mask(live, self.positives[p:], self.negatives, self.edges, budget)
        elif any(not m & live for m in self.negatives[n:]):
            live = None
        self.frontiers[size] = live, len(self.positives), len(self.negatives), len(self.edges)
        if live is None:
            return None
        # q & ~p identifies hypotheses that reject only the successor.
        self.conflicts.extend(b & ~a for a, b in self.edges[len(self.conflicts):])
        return repair(live, self.negatives, self.edges, budget, conflicts=self.conflicts)


class IncrementalChecks:
    """Keep the three fixed relations separate. Scope each hypothesis to one check."""

    def __init__(self, loop):
        self.loop = loop
        self.solvers = [z3.Solver() for _ in range(3)]
        self.solvers[0].add(loop.precondition)
        self.solvers[1].add(loop.guard, loop.transition)
        self.solvers[2].add(loop.exit_condition, z3.Not(loop.postcondition))

    def verify(self, candidate, budget):
        loop = self.loop
        now = z3.And(*(c.encode(loop.state) for c in candidate))
        later = z3.And(*(c.encode(loop.next_state) for c in candidate))
        queries = (("initialization", z3.Not(now)),
                   ("preservation", now, z3.Not(later)), ("exit", now))
        for solver, (phase, *terms) in zip(self.solvers, queries, strict=True):
            solver.push()
            try:
                solver.add(*terms)
                if budget.check(solver, "verification") == z3.sat:
                    m = solver.model()
                    after = state_values(m, loop.next_state) if phase == "preservation" else None
                    return Counterexample(phase, state_values(m, loop.state), after)
            finally:
                solver.pop()
        return None
