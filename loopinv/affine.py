"""Sparse affine update directions and branch-local auxiliary bounds for ICE."""

from __future__ import annotations

import math
from itertools import combinations, islice
from time import monotonic

from .algebra import nullspace
from .ice import Budget, Predicate, dot
from .masks import viable_mask
from .model import ExpressionParser
from .routing import rejection_table, rejects
from .templates import Evidence

MODES = ("off", "directions", "branches", "both")
WINDOW = 12
MIN_STEPS = 3
MAX_ROUNDS = 16
MAX_SUPPORTS = 256
MAX_BRANCHES = 8
MAX_ATOMS = 96


def displacement_rows(update):
    """For x' = A x + b return b and the nonzero columns of A - I."""
    rows = [tuple(t.constant for t in update)]
    for j in range(len(update)):
        rows.append(tuple(t.coefficients[j] - int(i == j) for i, t in enumerate(update)))
    return tuple(dict.fromkeys(row for row in rows if any(row)))


def sparse_normals(rows, width, degree, budget):
    """Enumerate minimal supports with a one-dimensional orthogonal complement."""
    if not rows:
        return
    for support in islice(combinations(range(width), degree), MAX_SUPPORTS):
        budget.remaining_ms()
        projected = [tuple(row[i] for i in support) for row in rows]
        basis = nullspace(projected, degree)
        if len(basis) != 1 or not all(basis[0]):
            continue
        scale = math.gcd(*basis[0])
        result = [0] * width
        for i, v in zip(support, basis[0]):
            result[i] = v // scale
        yield tuple(result)


def proposals(loop, mode, positive, budget, edges=()):
    """Propose equalities common to every update and halfspaces from individual updates."""
    width = len(loop.names)
    rows = [displacement_rows(update) for update in loop.syntax.updates]
    parser = ExpressionParser(loop.names)
    entry = [t.coefficients for t, _ in parser.comparisons(loop.syntax.entry)]
    free = nullspace(entry, width)

    def eligible(a):
        return all(dot(a, v) == 0 for v in free)

    if mode in ("directions", "both"):
        common = list(dict.fromkeys(v for branch in rows for v in branch))
        for degree in (2, 3):
            for a in sparse_normals(common, width, degree, budget):
                if eligible(a):
                    values = {dot(a, p) for p in positive}
                    if len(values) == 1:
                        yield Predicate(a, values.pop(), equality=True), "global", None
    if mode in ("branches", "both") and len(rows) > 1:
        # A direction conserved on one branch can increase or decrease elsewhere.
        # Neither orientation is assumed invariant. Try both at positive extrema.
        # Prefer actions matching observed failed steps. This ranking is only
        # a hint: distinct guards can have identical updates at a given point.
        def support(index):
            update = loop.syntax.updates[index]
            return sum(all(dot(t.coefficients, p) + t.constant == y for t, y in zip(update, q))
                       for p, q in edges)

        order = sorted(range(len(rows)), key=support, reverse=True)
        for index in order[:MAX_BRANCHES]:
            branch = rows[index]
            for a in sparse_normals(branch, width, 2, budget):
                if eligible(a):
                    for normal in (a, tuple(-c for c in a)):
                        yield Predicate(normal, max(dot(normal, p) for p in positive)), "branch", index


class AffineGuide:
    """A temporary strongest-conjunction search, using the ordinary verifier and history."""

    def __init__(self, mode):
        self.mode = mode
        self.pool = []
        self.fresh = set()
        self.stats = dict(mode=mode, start=0, atoms=[], sizes=[], elapsed_ms=0, stop="", evidence=[])

    def prepare(self, search, budget):
        data = Evidence.collect(search.history)
        if not data.positive or not data.negative:
            return
        self.stats["start"] = len(search.history)
        existing = set(search.pool)
        for atom, source, index in proposals(search.loop, self.mode, data.positive, budget, data.edges):
            if atom in existing or atom in self.fresh:
                continue
            self.pool.append(atom)
            self.fresh.add(atom)
            self.stats["atoms"].append(dict(source=source, branch=index, coefficients=atom.coefficients,
                                            bound=atom.bound, equality=atom.equality))
            if len(self.fresh) >= MAX_ATOMS:
                break
        if not self.fresh:
            self.stats["stop"] = "no-new-atoms"
            return
        # Avoid filling the temporary conjunction with every weaker constant.
        # Keep the tightest sample-compatible bound in each pool direction.
        tight = {}
        for atom in search.pool:
            if not isinstance(atom, Predicate) or atom.negated or atom.equality:
                continue
            if not all(atom.holds(p) for p in data.positive):
                continue
            old = tight.get(atom.coefficients)
            if old is None or atom.bound < old.bound:
                tight[atom.coefficients] = atom
        self.pool.extend(dict.fromkeys([*search.exit_atoms, *tight.values()]))

    def probe(self, search, budget: Budget):
        s = self.stats
        if s["stop"] or len(search.history) < WINDOW:
            return None
        if not s["start"] and sum(e.next_state is not None for e in search.history[-WINDOW:]) < MIN_STEPS:
            return None
        start = monotonic()
        try:
            if not s["start"]:
                self.prepare(search, budget)
                if not self.pool:
                    return None
            if len(s["sizes"]) >= MAX_ROUNDS:
                s["stop"] = "round-cap"
                return None
            # Each failed initialization removes false atoms. A preservation
            # counterexample eliminates consequents only if the source is accepted.
            # If this maximal conjunction accepts a negative, no subset can work.
            rows = rejection_table(search.history, lambda p: rejects(self.pool, p), budget)
            mask = viable_mask((1 << len(self.pool)) - 1, *rows, budget)
            if not mask:
                s["stop"] = "no-separator"
                return None
            candidate = tuple(atom for i, atom in enumerate(self.pool) if mask & (1 << i))
            if not self.fresh.intersection(candidate):
                s["stop"] = "no-survivors"
                return None
            # Keep the actual samples for offline replay and branch diagnostics.
            s["evidence"] = [(e.phase, e.state, e.next_state) for e in search.history]
            s["sizes"].append(len(candidate))
            return candidate
        finally:
            s["elapsed_ms"] = round(s["elapsed_ms"] + (monotonic() - start) * 1000, 6)
