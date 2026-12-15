"""Learn conditional affine equalities on ICE positives in different branch regions."""

from __future__ import annotations

from itertools import islice
from time import monotonic

from .ice import Budget, Congruence, Disjunction, Predicate, dot
from .masks import viable_mask
from .modular import normalized
from .routing import rejection_table, rejects
from .templates import Evidence

MAX_ARMS = 12
MAX_DIRECTIONS = 16
MAX_ROUNDS = 12


def hypotheses(arms, post, positive, limit, budget, guards=()):
    """Return a small set of regional equalities and global projection bounds."""
    arms = arms[:MAX_ARMS]
    regions = [(skip, [p for p in positive if not skip.holds(p)]) for skip in arms]
    regions = [(skip, next(normalized([skip.coefficients])), points)
               for skip, points in regions if 0 < len(points) < len(positive)]
    if not regions or not limit:
        return [], []
    clauses, bounds = [], []
    # Visit all regions for a direction before moving on to the next direction.
    # This keeps complementary pieces of a property together under the clause cap.
    # Guard projections often count down to exit. Keep their original bounds
    # instead of fitting accidental equalities on short execution prefixes.
    progress = set(normalized(guards))
    directions = (d for d in normalized(a.coefficients for a in (*post, *arms)) if d not in progress)
    for a in islice(directions, MAX_DIRECTIONS):
        budget.remaining_ms()
        values = {p: dot(a, p) for p in positive}
        low, high = min(values.values()), max(values.values())
        if low == high:
            bounds.append(Predicate(a, low, equality=True))
            continue
        bounds.extend((Predicate(a, high), Predicate(tuple(-v for v in a), -low)))
        for skip, direction, points in regions:
            if len(clauses) >= limit:
                break
            # Do not spend a slot relearning the branch comparison itself.
            if a == direction:
                continue
            local = {values[p] for p in points}
            if len(local) == 1:
                clauses.append(Disjunction(skip, Predicate(a, local.pop(), equality=True)))
    return clauses, bounds


class PhaseEqualities:
    """One bounded trial after the ordinary conjunction fails to fit the samples."""

    def __init__(self):
        self.pool = []
        self.stats = dict(start=0, clauses=[], sizes=[], stop="", elapsed_ms=0, evidence=[], prefix=[])

    @property
    def active(self):
        return bool(self.pool) and not self.stats["stop"]

    def prepare(self, search, arms, added, budget: Budget):
        s = self.stats
        s["start"] = len(search.history)
        start = monotonic()
        try:
            points = Evidence.collect(search.history).positive
            if search.modular:
                s["prefix"] = search.modular.prefix
                points.update(s["prefix"])
            guards = {t.coefficients for t in search.loop.guard_bounds}
            clauses, bounds = hypotheses(arms, search.exit_atoms, points, search.limit, budget, guards)
            if not clauses:
                s["stop"] = "no-clauses"
                return
            s["clauses"] = [c.display(search.loop.names) for c in clauses]
            # Sample extrema can be too strong before reaching the loop exit.
            # Retain the existing guard-derived bounds independently of them.
            support = [c for c in (*search.pool, *added) if isinstance(c, Congruence)
                       or isinstance(c, Predicate) and c.coefficients in guards]
            self.pool = list(dict.fromkeys([*clauses, *bounds, *support]))
            s["evidence"] = [(e.phase, e.state, e.next_state) for e in search.history]
        finally:
            s["elapsed_ms"] = (monotonic() - start) * 1000

    def probe(self, search, budget: Budget):
        s = self.stats
        if len(s["sizes"]) >= MAX_ROUNDS:
            s["stop"] = "round-cap"
            return None
        start = monotonic()
        try:
            rows = rejection_table(search.history, lambda p: rejects(self.pool, p), budget)
            mask = viable_mask((1 << len(self.pool)) - 1, *rows, budget)
            if not mask or not mask & ((1 << len(s["clauses"])) - 1):
                s["stop"] = "no-separator" if not mask else "no-clauses-left"
                return None
            candidate = tuple(c for i, c in enumerate(self.pool) if mask & (1 << i))
            s["sizes"].append(len(candidate))
            s["evidence"] = [(e.phase, e.state, e.next_state) for e in search.history]
            return candidate
        finally:
            s["elapsed_ms"] = round(s["elapsed_ms"] + (monotonic() - start) * 1000, 6)
