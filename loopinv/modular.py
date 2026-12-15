"""Bounded discovery of global modular atoms from ICE evidence and program updates."""

from __future__ import annotations

import math
from itertools import combinations, islice
from time import monotonic

import z3

from .algebra import nullspace
from .congruence import Congruence
from .ice import Budget, Predicate, dot
from .model import ExpressionParser, Loop
from .templates import Evidence

MODES = ("off", "parity", "gcd", "gcd-screened", "gcd-phase")
MAX_MODULUS = 32
MAX_DIRECTIONS = 128
MAX_ATOMS = 32


def divisors(g: int) -> tuple[int, ...]:
    """Zero has no preferred period. Keep composite divisors as well as primes."""
    if abs(g) < 2:
        return ()
    return tuple(m for m in range(min(abs(g), MAX_MODULUS), 1, -1) if g % m == 0)


def projected_gcd(direction, vectors) -> int:
    return math.gcd(*(dot(direction, v) for v in vectors))


def directions(width, pool):
    units = [tuple(int(i == j) for i in range(width)) for j in range(width)]
    yield from units
    for item in pool:
        if isinstance(item, Predicate) and any(item.coefficients):
            yield item.coefficients
    for left, right in combinations(units, 2):
        yield tuple(x + y for x, y in zip(left, right))


def normalized(rows):
    seen = set()
    for row in rows:
        scale = math.gcd(*row)
        if scale == 0:
            continue
        if next(x for x in row if x) < 0:
            scale = -scale
        key = tuple(x // scale for x in row)
        if key not in seen:
            seen.add(key)
            yield key


def sample_prefix(loop: Loop, budget: Budget, depth: int):
    """Sample a genuine short execution when assignments lack constant increments."""
    solver = z3.Solver()
    states = [loop.state]
    solver.add(loop.precondition)
    for _ in range(depth):
        after = tuple(z3.FreshInt("prefix") for _ in loop.names)
        solver.add(z3.substitute(z3.And(loop.guard, loop.transition),
                                 *zip(loop.state + loop.next_state, states[-1] + after)))
        states.append(after)
    if budget.check(solver, "generation") != z3.sat:
        return []
    model = solver.model()
    return [tuple(model.eval(v, model_completion=True).as_long() for v in point) for point in states]


class ModularGuide:
    """One expansion after conjunction UNSAT, keeping all previous ICE constraints."""

    def __init__(self, mode: str):
        self.mode = mode
        self.tried = False
        self.prefix = []
        self.stats = dict(mode=mode, tried=False, positives=0, prefix=0, directions=0,
                          queries=0, elapsed_ms=0, atoms=[])

    def discover(self, search, budget: Budget) -> list[Congruence]:
        self.tried = self.stats["tried"] = True
        started = monotonic()
        before = budget.queries["generation"]
        try:
            atoms = self._discover(search, budget)
            if self.mode == "gcd-screened":
                return self.screen(search.loop, atoms, budget)
            return atoms
        finally:
            self.stats["queries"] = budget.queries["generation"] - before
            self.stats["elapsed_ms"] = round((monotonic() - started) * 1000, 3)

    def screen(self, loop: Loop, atoms: list[Congruence], budget: Budget) -> list[Congruence]:
        """Prefer translation-invariant atoms and eliminate violations of the full entry."""
        active = list(zip(atoms, self.stats["atoms"]))
        if loop.deltas is not None:
            # Sufficient for preservation on translations. This optional filter may
            # miss relations that rely on infeasible branches or other conjuncts.
            active = [(c, info) for c, info in active if info["motion_gcd"] % c.modulus == 0]
        self.stats["motion_pruned"] = len(atoms) - len(active)
        before = len(active)
        while active:
            check = z3.Solver()
            check.add(loop.precondition, z3.Not(z3.And(*(c.encode(loop.state) for c, _ in active))))
            if budget.check(check, "generation") == z3.unsat:
                break
            model = check.model()
            point = tuple(model.eval(x, model_completion=True).as_long() for x in loop.state)
            active = [(c, info) for c, info in active if c.holds(point)]
        self.stats["entry_pruned"] = before - len(active)
        self.stats["atoms"] = [info for _, info in active]
        return [c for c, _ in active]

    def _discover(self, search, budget):
        loop = search.loop
        data = Evidence.collect(search.history)
        points = set(data.positive)
        if loop.deltas is None or not points:
            trace = sample_prefix(loop, budget, 2 if loop.deltas is None else 0)
            self.prefix = trace
            self.stats["prefix"] = len(trace)
            points.update(trace)
        self.stats["positives"] = len(points)
        if not points:
            return []
        origin = min(points)
        differences = [tuple(x - y for x, y in zip(p, origin)) for p in sorted(points) if p != origin]
        # A shift along the entry nullspace preserves the entire entry formula.
        # Every global modular conjunct must therefore accept those shifts.
        if loop.syntax:
            parser = ExpressionParser(loop.names)
            rows = [t.coefficients for t, _ in parser.comparisons(loop.syntax.entry)]
            differences.extend(nullspace(rows, len(loop.names)))
        updates = loop.deltas or data.deltas()
        atoms = {}
        for a in islice(normalized(directions(len(loop.names), search.pool)), MAX_DIRECTIONS):
            budget.remaining_ms()
            self.stats["directions"] += 1
            positive_gcd = projected_gcd(a, differences)
            motion_gcd = projected_gcd(a, updates)
            # Edges may come from unreachable states. Use their GCD as a proposal
            # only, never to veto a modulus supported by the positive samples.
            if self.mode == "parity":
                moduli = (2,) if positive_gcd or motion_gcd else ()
            else:
                moduli = sorted(set(divisors(positive_gcd) + divisors(motion_gcd)), reverse=True)
            for m in moduli:
                if positive_gcd % m:
                    continue
                candidate = Congruence(a, m, dot(a, origin))
                if candidate in atoms:
                    continue
                atoms[candidate] = None
                self.stats["atoms"].append(dict(direction=a, modulus=m, residue=candidate.residue,
                                                positive_gcd=positive_gcd, motion_gcd=motion_gcd))
                if len(atoms) >= MAX_ATOMS:
                    return list(atoms)
        return list(atoms)
