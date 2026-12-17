"""Lazy two-bound separators for ICE on a reduced relation graph."""

from __future__ import annotations

from types import SimpleNamespace

import z3

from .disjunctions import Separators
from .ice import SearchStopped


class LocalSeparators(Separators):
    """The source and target of an implication can be in different blocks.

    Each clause, however, belongs to just one relation. All original columns
    (including false and affine equalities) remain available as singletons.
    """

    def __init__(self, masks, budget):
        self.masks = masks
        # The global bit indices are exactly those of LocationMasks.rejection.
        view = SimpleNamespace(positives=masks.pos, negatives=masks.neg, edges=masks.edges,
                               prefix=0, block=masks.size, levels=(masks.size,))
        super().__init__(view, True, budget)
        self.numbers = 0
        self.ranges = []
        for offset, size, extra, bank in masks.blocks.values():
            start, end = offset + len(extra), offset + size
            if start < end:
                self.numbers |= (1 << end) - (1 << start)
                self.ranges.append((start, end, len(bank.constants)))
        # Cache only touched rows. Bound worst-case memory even with many locations.
        self.row_limit = (32 << 20) // (64 + (masks.size + 6)//7)

    def partners(self, left):
        if left == -1:
            return self.full
        if len(self.rows) >= self.row_limit:
            raise SearchStopped("local disjunction cache limit")
        for start, end, width in self.ranges:
            if start <= left < end:
                # Skip parallel bounds. Their disjunction is a singleton.
                next_axis = start + ((left-start)//width+1)*width
                return (1 << end) - (1 << next_axis)
        return 0

    def invariant(self, choices):
        result = {}
        for i, (offset, size, extra, bank) in self.masks.blocks.items():
            self.budget.remaining_ms()

            def atom(index):
                if not offset <= index < offset + size:
                    raise ValueError("cross-location disjunction")
                k = index - offset
                item = extra[k] if k < len(extra) else bank.decode(k-len(extra))
                return item.encode(self.masks.graph.x[:bank.width])

            clauses = [atom(b) if a == -1 else z3.Or(atom(a), atom(b))
                       for a, b in choices if offset <= b < offset+size]
            result[i] = z3.And(*clauses) if clauses else z3.BoolVal(True)
        return result


def select_local(masks, budget, stats):
    engine = LocalSeparators(masks, budget)
    stats["local_rounds"] = stats.get("local_rounds", 0) + 1
    choices = engine.select()
    stats["local_rows"] = stats.get("local_rows", 0) + engine.visited
    if choices is None:
        return None
    stats["local_pairs"] = sum(a >= 0 for a, _ in choices)
    return engine.invariant(choices)
