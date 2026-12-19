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


class OrderedSeparators(LocalSeparators):
    """Skip whole axes without changing the first legal separator.

    Thresholds for a direction are sorted. A target rejects a prefix of them.
    Moving right in that prefix weakens the left disjunct, so the set of legal
    right partners can only grow, even after close() adds forced positives.
    """

    def options(self, target):
        # Fixed columns and accumulating examples make failed separations
        # permanent within this learn() call, including across ICE rounds.
        if target in self.masks.forced:
            return -1, 0
        single = self.viable(-1) & target
        if single:
            return -1, single
        for start, end, width in self.ranges:
            if not target & ((1 << end) - (1 << start)):
                continue
            mask = (1 << width)-1
            for first in range(start, end, width):
                prefix = (target >> first) & mask
                if not prefix:
                    continue
                last = first + prefix.bit_length()-1
                if not self.viable(last) & target:
                    continue
                while first < last:
                    mid = (first+last)//2
                    if self.viable(mid) & target:
                        last = mid
                    else:
                        first = mid+1
                return first, self.viable(first) & target
        self.masks.forced.add(target)
        return -1, 0


def select_local(masks, budget, stats):
    elastic = getattr(masks, "forced", None) is not None
    reuse = elastic and getattr(masks, "incremental_local", False)
    if reuse:
        from .incremental_local import IncrementalLocal
        if not hasattr(masks, "local_engine"):
            masks.local_engine = IncrementalLocal(masks, budget)
        engine = masks.local_engine
    else:
        engine = (OrderedSeparators if elastic else LocalSeparators)(masks, budget)
    stats["local_rounds"] = stats.get("local_rounds", 0) + 1
    if elastic:
        choices = engine.select(repair_stats=stats)
        stats["forced_masks"] = len(masks.forced)
        if reuse:
            stats.update(local_reused=engine.reused, local_edge_scans=engine.scans)
    else:
        choices = engine.select()
    stats["local_rows"] = stats.get("local_rows", 0) + engine.visited
    if choices is None:
        return None
    stats["local_pairs"] = sum(a >= 0 for a, _ in choices)
    return engine.invariant(choices)
