"""Synthesize local separators for a demand in an ICE context.

The examples constrain a search heuristic only. A separator is never installed
as a global invariant without induction and certificate validation.
"""

from __future__ import annotations

from dataclasses import dataclass
from itertools import combinations

import z3


@dataclass(frozen=True)
class Bound:
    """xi - xj <= limit, with None denoting the constant zero."""

    i: int | None
    j: int | None
    limit: int

    def term(self, state):
        if self.i is None:
            return -state[self.j]
        return state[self.i] if self.j is None else state[self.i]-state[self.j]

    def holds(self, state):
        return self.term(state) <= self.limit

    def text(self):
        left = "0" if self.i is None else f"x{self.i}"
        if self.j is not None:
            left += f"-x{self.j}"
        return f"{left}<={self.limit}"


@dataclass(frozen=True)
class Clause:
    atoms: tuple[Bound, ...]
    kind: str = "pair"

    def holds(self, point):
        return any(a.holds(point) for a in self.atoms)

    def encode(self, state):
        return z3.Or(*(a.holds(state) for a in self.atoms))

    def text(self):
        return " or ".join(a.text() for a in self.atoms)


def pairs(bank, supports, demand, budget):
    """Enumerate all fitting axis pairs, including distinct atoms with tied masks.

    Retain the weakest cut rejecting the demand per direction. A stronger cut
    cannot recover a rejected sample. Keep tied atoms for subsequent refitting.
    """
    points = sorted(set(supports))
    if not points or demand in points:
        return
    if any(bank.key(p) != bank.key(demand) for p in points):
        raise ValueError("mixed contexts")
    levels = bank.vector(demand)
    vectors = [bank.vector(p) for p in points]
    masks = []
    full = (1 << len(points))-1
    for k,level in enumerate(levels):
        if not level:
            continue
        mask = sum(1 << n for n,v in enumerate(vectors) if v[k] < level)
        if not mask or mask == full:
            continue
        i,j = bank.axes[k//2]
        if k%2:
            i,j = j,i
        masks.append((mask, Bound(i,j,bank.cuts[level-1])))
    for n, ((left,a),(right,b)) in enumerate(combinations(masks,2)):
        if n%128 == 0:
            budget.remaining_ms()
        if left|right == full:
            yield Clause((a,b))
