"""Fit guarded linear bounds to ICE evidence without materializing a Cartesian pool."""

from __future__ import annotations

from bisect import bisect_left
from itertools import combinations, product

from .ice import Disjunction, Predicate
from .masks import viable_mask

# Limit the size of a rejection mask, not the number of examples it must satisfy.
MAX_COLUMNS = 262144
MAX_AXES = 512
MAX_GUARDS = 64
MAX_CLAUSES = 24


def directions(loop, atoms):
    """Sparse integer directions. Keep syntax before optional small-coefficient pairs."""
    bits = set(loop.bool_slots)
    slots = [i for i in range(len(loop.state)) if i not in bits]
    for i in slots:
        yield ((i, -1),)
        yield ((i, 1),)
    for atom in atoms:
        axis = tuple((i, a) for i, a in enumerate(atom.coefficients) if a)
        if len(axis) >= 2 and all(i not in bits for i, _ in axis):
            yield axis
            yield tuple((i, -a) for i, a in axis)
    for weight in (1, 2):
        for i, j in combinations(slots, 2):
            for a, b in product((1, -1), repeat=2):
                yield ((i, weight*a), (j, b))
                if weight != 1:
                    yield ((i, a), (j, weight*b))


def repair(available, negatives, edges, budget, *, conflicts=None):
    """Extract a small consistent conjunction, with deterministic tie breaking.

    A point's mask contains the hypotheses it falsifies. If a selected bound
    rejects a required successor, we must also reject its implication source.
    Intersecting viable choices greedily covers more obligations in one pass.
    """
    selected = 0
    for _ in range(MAX_CLAUSES+1):
        budget.remaining_ms()
        missing = [m for m in negatives if not m & selected]
        missing.extend(p for p, q in edges if q & selected and not p & selected)
        if not missing:
            return selected
        choices = available & missing[0]
        for m in missing[1:]:
            choices = choices & m or choices
        for i, (p, q) in enumerate(edges):
            if not p & selected:
                if conflicts is None:
                    choices = choices & (p | ~q) or choices
                else:
                    choices = (choices ^ (choices & conflicts[i])) or choices
        if not choices:
            return None
        selected |= choices & -choices
    return None


class GuardedSearch:
    """An ICE selector over finite sparse directions and ordered thresholds.

    Block 0 contains unconditional linear predicates. Two more blocks per bit
    represent the same predicates when that bit is 0 or 1. Only the selected
    bits are decoded into printable proof candidates.
    """

    def __init__(self, loop, atoms, budget, post=()):
        self.width = len(loop.state)
        focus = {i for atom in post if atom.equality
                 for i, a in enumerate(atom.coefficients) if a}
        self.bits = tuple(sorted(loop.bool_slots, key=lambda i: i not in focus))
        self.guards = self.bits[:MAX_GUARDS]
        self.points = {}
        self.stats = dict(guarded_rounds=0, guarded_selected=0, guarded_proof=0)
        self.history = []
        self.positives, self.negatives, self.edges = [], [], []
        # Neighboring thresholds account for strict integral comparisons.
        values = sorted(loop.constants, key=lambda x: (abs(x), x))
        nearby = {x + d for x in values[:9] for d in (-1, 1)}
        self.constants = sorted(set(values[:33]) | nearby)
        self.axes = []
        seen = set()
        n = len(self.constants)
        bound = min(MAX_AXES, MAX_COLUMNS // ((1 + 2*len(self.guards))*n))
        for axis in directions(loop, atoms):
            budget.remaining_ms()
            if axis in seen:
                continue
            seen.add(axis)
            self.axes.append(axis)
            if len(self.axes) == bound:
                break
        self.block = len(self.axes)*n
        self.prefix = 2*len(self.bits)
        unary = sum(len(a) == 1 for a in self.axes)*n
        self.levels = tuple(dict.fromkeys((self.prefix + unary, self.prefix + self.block,
                                           self.prefix + self.block*(1 + 2*len(self.guards)))))
        self.stats["guarded_columns"] = self.levels[-1]
        self.cache = {}

    def reject(self, point):
        if point not in self.points:
            bits = sum(1 << (2*j + point[i]) for j, i in enumerate(self.bits)
                       if point[i] in (0, 1))
            # For each direction the violated thresholds are one prefix.
            block = 0
            n = len(self.constants)
            for j, axis in enumerate(self.axes):
                value = sum(point[i]*a for i, a in axis)
                k = bisect_left(self.constants, value)
                block |= ((1 << k)-1) << (j*n)
            active = block
            for j, i in enumerate(self.guards):
                if point[i] in (0, 1):
                    active |= block << ((1 + 2*j + point[i])*self.block)
            self.points[point] = bits | (active << self.prefix)
        return self.points[point]

    def decode(self, index):
        if index in self.cache:
            return self.cache[index]

        def predicate(axis, bound, equality=False, negated=False):
            coeffs = [0]*self.width
            for i, a in axis:
                coeffs[i] = a
            return Predicate(tuple(coeffs), bound, equality, negated)

        if index < self.prefix:
            # index 2*j rejects zero, index 2*j+1 rejects one.
            atom = predicate(((self.bits[index//2], 1),), index % 2, True, True)
        else:
            block, offset = divmod(index-self.prefix, self.block)
            axis, threshold = divmod(offset, len(self.constants))
            atom = predicate(self.axes[axis], self.constants[threshold])
            if block:
                j, value = divmod(block-1, 2)
                skip = predicate(((self.guards[j], 1),), value, True, True)
                atom = Disjunction(skip, atom)
        self.cache[index] = atom
        return atom

    def observe(self, history, budget):
        for example in history[len(self.history):]:
            budget.remaining_ms()
            before = self.reject(example.state)
            if example.phase == "initialization":
                self.positives.append(before)
            elif example.next_state is not None:
                self.edges.append((before, self.reject(example.next_state)))
            else:
                self.negatives.append(before)
            self.history.append(example)

    def fit(self, size, budget):
        live = viable_mask((1 << size)-1, self.positives, self.negatives, self.edges, budget)
        return None if live is None else repair(live, self.negatives, self.edges, budget)

    def select(self, history, budget):
        self.observe(history, budget)
        for size in self.levels:
            selected = self.fit(size, budget)
            if selected is None:
                continue
            items = []
            while selected:
                bit = selected & -selected
                items.append(self.decode(bit.bit_length()-1))
                selected ^= bit
            self.stats["guarded_rounds"] += 1
            self.stats["guarded_selected"] += sum(isinstance(x, Disjunction) for x in items)
            return tuple(items)
        return None
