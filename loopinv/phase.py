"""M5.3: infer guarded congruences from transitions inside and into a region."""

from __future__ import annotations

from itertools import islice
from time import monotonic

import z3

from .congruence import Congruence
from .ice import Budget, Disjunction, Predicate, dot
from .masks import viable_mask
from .modular import MAX_DIRECTIONS, directions, divisors, normalized, projected_gcd
from .routing import rejection_table, rejects
from .templates import Evidence

MAX_REGIONS = 8
MAX_CONDITIONAL = 16


def phase_skips(arms):
    """Return the outside literal of each region. Include implicit else arms."""
    seen = {}
    for arm in arms:
        for negated in (arm.negated, not arm.negated):
            if negated and not arm.equality:
                # Integers: not (a.x <= b) iff -a.x <= -b-1.
                skip = Predicate(tuple(-v for v in arm.coefficients), -arm.bound - 1)
            else:
                skip = Predicate(arm.coefficients, arm.bound, arm.equality, negated)
            seen[skip] = None
    return tuple(seen)[:MAX_REGIONS]


def entry_hint(loop, skip, budget):
    """One possible initial or crossing target, never a new ICE positive."""
    outside = skip.encode(loop.state)
    inside_next = z3.Not(skip.encode(loop.next_state))
    initial = z3.substitute(loop.precondition, *zip(loop.state, loop.next_state))
    solver = z3.Solver()
    solver.add(inside_next, z3.Or(initial, z3.And(outside, loop.guard, loop.transition)))
    if budget.check(solver, "generation") != z3.sat:
        return None
    model = solver.model()
    return tuple(model.eval(x, model_completion=True).as_long() for x in loop.next_state)


def inductive_subset(loop, proposed, budget):
    """Drop candidates with an entry or step violation, including boundary crossings."""
    violations = {}
    for atom in proposed:
        now, after = atom.encode(loop.state), atom.encode(loop.next_state)
        violations[atom] = z3.Or(z3.And(loop.precondition, z3.Not(now)),
                                 z3.And(now, loop.guard, loop.transition, z3.Not(after)))
    while violations:
        solver = z3.Solver()
        solver.add(z3.Or(*violations.values()))
        if budget.check(solver, "generation") == z3.unsat:
            break
        model = solver.model()
        violations = {a: v for a, v in violations.items()
                      if not z3.is_true(model.eval(v, model_completion=True))}
    return {a: proposed[a] for a in violations}


def fits_history(search, proposed, budget):
    """Test the largest conjunction allowed by the ICE examples, ignoring slot limits."""
    pool = [*search.pool, *proposed]
    rows = rejection_table(search.history, lambda p: rejects(pool, p), budget)
    return viable_mask((1 << len(pool)) - 1, *rows, budget) is not None


class PhaseGuide:
    """One bounded expansion after global GCD candidates fail to fit ICE."""

    def __init__(self):
        self.tried = False
        self.stats = dict(tried=False, regions=0, proposed=0, incompatible=False,
                          queries=0, elapsed_ms=0, atoms=[])

    def discover(self, search, arms, budget: Budget) -> list[Disjunction]:
        self.tried = self.stats["tried"] = True
        before = budget.queries["generation"]
        started = monotonic()
        try:
            budget.remaining_ms()
            skips = phase_skips(arms)
            if not skips:
                return []
            data = Evidence.collect(search.history)
            vectors = list(islice(normalized(directions(len(search.loop.names), search.pool)),
                                   MAX_DIRECTIONS))
            proposed = {}
            for skip in skips:
                budget.remaining_ms()
                # A fixed mode flag partitions inputs but never changes phase.
                if search.loop.deltas and not projected_gcd(skip.coefficients, search.loop.deltas):
                    continue
                local = data.local(skip)
                if not local.negative:
                    continue
                # Only internal edges contribute to the step GCD. A crossing may
                # suggest a residue, even when its source is not known reachable.
                motions = local.deltas()
                if not motions and len(local.positive) < 2:
                    continue
                self.stats["regions"] += 1
                crossings = {q for p, q in data.edges if skip.holds(p) and not skip.holds(q)}
                for atom, info in self.candidates(search, skip, local, motions, crossings, vectors, budget):
                    proposed.setdefault(atom, info)
                    if len(proposed) >= MAX_CONDITIONAL:
                        break
                if len(proposed) >= MAX_CONDITIONAL:
                    break
            self.stats["proposed"] = len(proposed)
            if not proposed:
                return []
            if not fits_history(search, proposed, budget):
                self.stats["incompatible"] = True
                return []
            kept = inductive_subset(search.loop, proposed, budget)
            if kept and len(kept) < len(proposed) and not fits_history(search, kept, budget):
                self.stats["incompatible"] = True
                return []
            self.stats["atoms"] = list(kept.values())
            return list(kept)
        finally:
            self.stats["queries"] = budget.queries["generation"] - before
            self.stats["elapsed_ms"] = round((monotonic() - started) * 1000, 3)

    @staticmethod
    def candidates(search, skip, local, motions, crossings, vectors, budget):
        points = sorted(local.positive)
        differences = [tuple(x - y for x, y in zip(p, points[0])) for p in points[1:]]
        origins = points[:1] or sorted(crossings)[:4]
        source = "positive" if points else "crossing"
        for a in vectors:
            budget.remaining_ms()
            gp = projected_gcd(a, differences)
            gd = projected_gcd(a, motions)
            for m in sorted(set(divisors(gd) + divisors(gp)), reverse=True):
                if gp % m:
                    continue
                if not origins:
                    hint = entry_hint(search.loop, skip, budget)
                    if hint is None:
                        return
                    origins, source = [hint], "model"
                for origin in origins:
                    atom = Congruence(a, m, dot(a, origin))
                    if atom in search.pool:
                        continue
                    rejected = sum(not atom.holds(p) for p in local.negative)
                    if not rejected:
                        continue
                    yield Disjunction(skip, atom), dict(
                        skip=skip.display(search.loop.names), direction=a, modulus=m,
                        residue=atom.residue, positive_gcd=gp, motion_gcd=gd,
                        origin=origin, source=source, rejected=rejected, edges=len(local.edges))
