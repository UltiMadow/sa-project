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


def filter_reachable(loop, key_guard, options, depth, budget, stats, *, cache=None):
    """Challenge successive fits on concrete prefixes, retaining the current depth.

    Every surviving candidate still needs an induction check. Restart at depth
    zero after a refit since earlier checks concern a different clause.
    """
    if cache is not None:
        if cache.loop is not loop:
            raise ValueError("wrong prefix program")
        return cache.choose(key_guard,options,depth,budget,stats)
    from .bmc import Unrolling

    stats.update(rejected=0, refutations=0, probes=0)
    active = list(options)
    for _ in range(64):
        if not active:
            break
        first = active[0]
        target = z3.And(key_guard,z3.Not(first.encode(loop.state)))
        search = Unrolling(loop)
        for i in range(depth+1):
            budget.remaining_ms()
            if i:
                search.extend()
            stats["probes"] += 1
            path = search.probe(budget,target=target)
            if path is not None:
                point = path[-1]
                kept = [c for c in active if c.holds(point)]
                if len(kept) == len(active):
                    raise ValueError("inconsistent separator")
                stats["refutations"] += 1
                stats["rejected"] += len(active)-len(kept)
                active = kept
                break
        else:
            return first
    return None


def additional(loop, bank, supports, demand, budget):
    """Use omitted bits, exact sample extrema and locally guarded extrema."""
    points = sorted(set(supports))
    if not points or demand in points:
        return
    bits = set(loop.bool_slots)
    unused = sorted(bits-set(bank.bits))
    active = {i for i,j in bank.axes if j is None}
    ints = [i for i in range(len(demand)) if i not in bits]
    branches = [((),points)]
    for i in unused:
        subset = [p for p in points if p[i] == demand[i]]
        atom = Bound(i,None,0) if demand[i] else Bound(None,i,-1)
        if not subset:
            yield Clause((atom,), "bit")
        elif len(subset) < len(points):
            branches.append(((atom,),subset))
    for guards,subset in branches:
        for n,(i,j) in enumerate(combinations([*ints,None],2)):
            if n%32 == 0:
                budget.remaining_ms()
            for a,b in ((i,j),(j,i)):
                term = Bound(a,b,0).term
                limit = max(map(term,subset))
                if term(demand) <= limit:
                    continue
                kind = "threshold" if i in active and (j is None or j in active) else "axis"
                yield Clause((*guards,Bound(a,b,limit)), "split" if guards else kind)
