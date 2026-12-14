"""Bounded, reversible preferences for the existing linear ICE learner."""

from __future__ import annotations

from dataclasses import dataclass
from itertools import combinations
from time import monotonic

import z3

from .algebra import nullspace
from .ice import Budget, Counterexample, Predicate, SearchStopped, dot

MODES = ("plain", "sparse", "directions", "both")
MAX_TRIALS = 6
TRIAL_MS = 100
MAX_VARIABLES = 12
Point = tuple[int, ...]


def difference(after: Point, before: Point) -> Point:
    return tuple(y - x for x, y in zip(before, after))


@dataclass
class Evidence:
    positive: set[Point]
    negative: set[Point]
    edges: list[tuple[Point, Point]]

    @classmethod
    def collect(cls, history: list[Counterexample]) -> Evidence:
        positive = {e.state for e in history if e.phase == "initialization"}
        negative = {e.state for e in history if e.phase == "exit"}
        edges = [(e.state, e.next_state) for e in history if e.next_state is not None]
        # An unlabeled source does not force a positive successor.
        while True:
            size = len(positive) + len(negative)
            for p, q in edges:
                if p in positive:
                    positive.add(q)
                if q in negative:
                    negative.add(p)
            if size == len(positive) + len(negative):
                return cls(positive, negative, edges)

    def local(self, skip: Predicate) -> Evidence:
        # skip is the negated guard. A step crossing the guard need not preserve
        # the local relation on its own, so exclude it from direction inference.
        return Evidence({p for p in self.positive if not skip.holds(p)},
                        {p for p in self.negative if not skip.holds(p)},
                        [(p, q) for p, q in self.edges if not skip.holds(p) and not skip.holds(q)])

    def deltas(self) -> list[Point]:
        return sorted({difference(q, p) for p, q in self.edges if q != p})

    def support(self, width: int, size: int) -> tuple[int, ...]:
        """Rank features by separation on close pairs and by observed motion."""
        motion = self.deltas()
        pairs = [(p, n) for p in sorted(self.positive)[:24] for n in sorted(self.negative)[:24]]
        scores = [0.0] * width
        for p, n in pairs:
            diff = [i for i in range(width) if p[i] != n[i]]
            for i in diff:
                scores[i] += 1 / len(diff)
        active = [sum(d[i] != 0 for d in motion) for i in range(width)]
        ranked = sorted(range(width), key=lambda i: (-scores[i], -active[i], i))[:MAX_VARIABLES]
        # A projection that identifies a positive and negative may still be useful
        # in a conjunction. Use coverage only for ranking, never as a hard filter.
        masks = {i: sum(1 << j for j, (p, n) in enumerate(pairs) if p[i] != n[i]) for i in ranked}

        def rank(indices):
            mask = 0
            for i in indices:
                mask |= masks[i]
            return mask.bit_count(), sum(active[i] > 0 for i in indices), sum(scores[i] for i in indices)

        return tuple(sorted(max(combinations(ranked, size), key=rank)))


def crossing_points(data: Evidence, arms: tuple[Predicate, ...]) -> list[Point]:
    """Predict the first integer guard crossing along a sampled constant step.

    Predictions are only intercept suggestions. They are never labeled as reachable.
    """
    result = []
    for skip in arms:
        if skip.equality or not skip.negated:
            continue
        local = data.local(skip)
        for d in local.deltas()[:8]:
            speed = dot(skip.coefficients, d)
            if speed <= 0:
                continue
            for p in sorted(local.positive)[:8]:
                steps = (skip.bound - dot(skip.coefficients, p)) // speed + 1
                result.append(tuple(x + steps * dx for x, dx in zip(p, d)))
    return result


def branch_origins(data: Evidence, arms: tuple[Predicate, ...]) -> list[Point | None]:
    crossings = crossing_points(data, arms)
    origins = []
    for skip in arms:
        local = data.local(skip)
        predicted = next((p for p in crossings if not skip.holds(p)), None)
        origins.append(min(local.positive, default=predicted))
    return origins


def term(coefficients, point: Point):
    return z3.Sum([v * c for v, c in zip(coefficients, point) if c])


class TemplateGuide:
    """Restrict a few Optimize calls. Never change the permanent ICE samples."""

    def __init__(self, mode: str, derived_offsets: bool):
        self.mode = mode
        self.derived_offsets = derived_offsets
        self.trials = self.hits = self.timeouts = self.fallbacks = 0
        self.sparse = self.directed = self.local = self.offsets = 0
        self.elapsed = 0.0
        self.last_supports = []
        self.last_directions = []
        self.disabled = False

    def restrictions(self, search, data: Evidence, size: int) -> list:
        constraints = []
        self.last_supports, self.last_directions = [], []
        for atom in search.atoms:
            sample = data.local(atom.arms[0]) if search.by_branch else data
            if self.mode in ("sparse", "both") and size < len(atom.a):
                support = sample.support(len(atom.a), size)
                constraints.extend(v == 0 for i, v in enumerate(atom.a) if i not in support)
                self.last_supports.append([search.loop.names[i] for i in support])
                # At full affine rank no nonzero equation on this projection
                # contains all its forced positives. Never apply globally to a gated atom.
                if len(sample.positive) > size and not search.by_branch:
                    origin = min(sample.positive)
                    rows = [tuple(p[i] - origin[i] for i in support) for p in sorted(sample.positive)]
                    if not nullspace(rows, size):
                        constraints.append(z3.Implies(atom.arm == 0, z3.Not(atom.equality)))
            if self.mode not in ("directions", "both"):
                continue
            # The branch-equality stage has one preassigned guard per atom.
            # Later stages can select a global or any observed branch relation.
            contexts = [(1, sample)] if search.by_branch else [(0, sample)] + [
                (i, data.local(skip)) for i, skip in enumerate(atom.arms, 1)]
            options = []
            for index, subset in contexts:
                deltas = subset.deltas()
                if not deltas:
                    continue
                self.last_directions.append((index, deltas))
                products = [term(atom.a, d) for d in deltas]
                movement = [z3.If(atom.equality, value == 0, value <= 0) for value in products]
                # Avoid fitting a constant of an unrelated, unmoving variable.
                moving = [v != 0 for i, v in enumerate(atom.a) if any(d[i] for d in deltas)]
                if not search.by_branch:
                    movement.append(z3.Or(*moving))
                options.append(z3.And(atom.arm == index, *movement))
            if options:
                constraints.append(z3.Or(*options))
        return constraints

    def try_fit(self, search, budget: Budget):
        if (self.mode == "plain" or self.disabled or self.trials >= MAX_TRIALS
                or len(search.atoms) > 1 and not search.by_branch):
            return None
        start = monotonic()
        try:
            data = Evidence.collect(search.history)
            width = len(search.loop.names)
            # Widen after an unsuccessful fitted candidate as well as on UNSAT.
            sizes = [2, 3] if self.mode in ("sparse", "both") and width > 3 else [2]
            if self.hits and not search.by_branch:
                sizes = [3]
            for size in sizes:
                budget.remaining_ms()
                rules = self.restrictions(search, data, size)
                if not rules or self.trials >= MAX_TRIALS:
                    break
                self.trials += 1
                self.sparse += int(bool(self.last_supports))
                self.directed += int(bool(self.last_directions))
                self.local += int(any(index for index, _ in self.last_directions))
                opt = search.optimizer
                opt.push()
                try:
                    opt.add(*rules)
                    try:
                        status = budget.check(opt, "selection", deadline=monotonic() + TRIAL_MS / 1000)
                    except SearchStopped:
                        budget.remaining_ms()  # global and linear hard deadlines still win
                        self.timeouts += 1
                        break
                    if status == z3.sat:
                        self.hits += 1
                        return search.decode(opt.model())
                finally:
                    opt.pop()
            self.fallbacks += 1
            self.disabled = True
            return None
        finally:
            self.elapsed += monotonic() - start

    def statistics(self) -> dict:
        return dict(template_mode=self.mode, template_trials=self.trials, template_hits=self.hits,
                    template_timeouts=self.timeouts, template_fallbacks=self.fallbacks,
                    sparse_trials=self.sparse, direction_trials=self.directed, branch_trials=self.local,
                    offset_origins=self.offsets, template_ms=round(self.elapsed * 1000, 3),
                    supports=self.last_supports, directions=self.last_directions)
