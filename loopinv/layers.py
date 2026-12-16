"""Add binary bounds on demand when unary and program atoms cannot fit ICE samples."""

from __future__ import annotations

from bisect import bisect_left
from itertools import combinations

from .ice import Budget, Candidate, Counterexample, Predicate
from .masks import choose_helpers
from .model import Loop
from .routing import rejection_table

# Bound the optional preselection work on very wide states. The normal adaptive
# learner can still proceed if a batch does not separate the samples.
MAX_PAIRS = 1024


# The estimate includes the false predicate, unary bounds and ordered differences.
EAGER_LIMIT = 512


def pool_size(loop: Loop) -> int:
    width = len(loop.names)
    return 1 + len(loop.constants)*width*(width+1)


def extension(loop: Loop, pool: list[Candidate], history: list[Counterexample],
              budget: Budget) -> list[Predicate]:
    """Choose new pair predicates for this history, without allocating Z3 selectors.

    Each column is the bit set of rejected sample points. Equal columns are
    interchangeable on this history only. Recompute them on the next conflict.
    """
    points = list(dict.fromkeys(p for e in history for p in (e.state, e.next_state) if p is not None))
    if not points or len(loop.names) < 2:
        return []
    known = set()
    for atom in pool:
        budget.remaining_ms()
        known.add(sum(1 << i for i, p in enumerate(points) if not atom.holds(p)))

    # Sort varying coordinates first. Repeated columns need at most two
    # representatives to realize every binary projection on the samples.
    groups = {}
    for i, column in enumerate(zip(*points)):
        groups.setdefault(column, []).append(i)
    columns = sorted(groups, key=lambda c: -len(set(c)))
    indices = [i for column in columns for i in groups[column][:2]]
    bounds = sorted(loop.constants)
    options = {}
    for count, (i, j) in enumerate(combinations(indices, 2)):
        if count == MAX_PAIRS:
            break
        budget.remaining_ms()
        for a, b in ((1, -1), (-1, 1), (1, 1), (-1, -1)):
            values = [a*p[i] + b*p[j] for p in points]
            # A threshold only changes the partition on crossing an observed
            # value. Keep the first available constant for each partition.
            for value in sorted(set(values))[:-1]:
                pos = bisect_left(bounds, value)
                if pos == len(bounds):
                    break
                bound = bounds[pos]
                mask = sum(1 << k for k, v in enumerate(values) if v > bound)
                if mask and mask not in known:
                    options.setdefault(mask, (i, a, j, b, bound))
    if not options:
        return []

    # Prefer existing choices on coverage ties. The helper respects positive,
    # negative and implication examples, including implication chains.
    masks = [*options, *sorted(known)]
    rejects = {}
    for k, point in enumerate(points):
        budget.remaining_ms()
        rejects[point] = sum(1 << idx for idx, mask in enumerate(masks) if mask & (1 << k))
    rows = rejection_table(history, rejects.__getitem__, budget)
    chosen = choose_helpers((1 << len(masks))-1, *rows, budget)
    if not chosen:
        return []
    result = []
    for idx, (i, a, j, b, bound) in enumerate(options.values()):
        if chosen & (1 << idx):
            direction = [0] * len(loop.names)
            direction[i], direction[j] = a, b
            result.append(Predicate(tuple(direction), bound))
    return result
