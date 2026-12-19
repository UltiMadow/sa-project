"""Incremental version of viable_mask + ordered repair for one location bank."""

from dataclasses import dataclass

from .guarded import MAX_CLAUSES


@dataclass(slots=True)
class Prefix:
    # Outputs of the three ordered filters at a fixed selected bit set.
    # None means no unsatisfied obligation. Zero means no possible choice.
    negatives: int | None
    required: int | None
    choices: int | None


def narrow(current, mask, live):
    if current is None:
        return live & mask
    return current & mask or current


class IncrementalSelector:
    """Consume append-only rejection masks for a fixed, disjoint column layout.

    For each unfired implication, watch one live predicate rejecting its
    source. Losing it requires either a new witness or excluding every
    predicate rejecting the successor. A fired edge never needs another visit.
    """

    def __init__(self, size):
        self.live = (1 << size)-1
        self.watch = {}  # bit index -> edges witnessed by that bit
        self.conflicts = []
        self.prefixes = {}
        self.p = self.n = self.e = 0
        self.impossible = False
        self.edge_visits = self.reused = self.filters = 0

    def _remove(self, mask, pending):
        removed = mask & self.live
        if not removed:
            return
        self.live ^= removed
        # Only enqueue edges whose witness actually disappeared.
        for k in tuple(self.watch):
            if (removed >> k) & 1:
                pending.extend(self.watch.pop(k))

    def _propagate(self, pos, edges, budget):
        pending = list(range(self.e, len(edges)))
        for mask in pos[self.p:]:
            self._remove(mask, pending)
        while pending:
            if self.edge_visits % 64 == 0:
                budget.remaining_ms()
            self.edge_visits += 1
            i = pending.pop()
            src,dst = edges[i]
            witnesses = src & self.live
            if witnesses:
                self.watch.setdefault(witnesses.bit_length()-1, []).append(i)
            else:
                self._remove(dst, pending)

    def _step(self, selected, neg, edges, old):
        # Follow guarded.repair exactly. Appended negatives precede ALL edge
        # obligations, so a changed filter output invalidates the next stage.
        negatives = old.negatives if old else None
        for mask in neg[self.n if old else 0:]:
            if not selected & mask:
                negatives = narrow(negatives, mask, self.live)

        resume = old is not None and negatives == old.negatives
        required = old.required if resume else negatives
        for src,dst in edges[self.e if resume else 0:]:
            if selected & dst and not selected & src:
                required = narrow(required, src, self.live)
        if required is None:
            return Prefix(negatives, None, None)

        resume = old is not None and required == old.required
        choices = old.choices if resume else required
        start = self.e if resume else 0
        self.reused += start
        self.filters += len(edges)-start
        for i in range(start, len(edges)):
            # A conflict is a bit rejecting dst but accepting src. As in
            # repair(), only narrow a nonempty set if an alternative survives.
            excluded = choices & self.conflicts[i]
            if excluded and excluded != choices and not selected & edges[i][0]:
                choices ^= excluded
        return Prefix(negatives, required, choices)

    def select(self, pos, neg, edges, budget):
        budget.remaining_ms()
        if self.impossible:
            return None
        previous = self.live
        self._propagate(pos, edges, budget)
        changed = self.live != previous
        if any(not mask & self.live for mask in neg[0 if changed else self.n:]):
            self.impossible = True
            return None
        self.conflicts.extend(dst & ~src for src,dst in edges[self.e:])

        # Keep only the previous greedy path. A different live set can make
        # earlier greedy intersections empty, so recompute that path in full.
        cached = {} if changed else self.prefixes
        path = {}
        selected = 0
        result = None
        for _ in range(MAX_CLAUSES+1):
            budget.remaining_ms()
            step = self._step(selected, neg, edges, cached.get(selected))
            path[selected] = step
            if step.choices is None:
                result = selected
                break
            if not step.choices:
                break
            selected |= step.choices & -step.choices
        self.prefixes = path
        self.p,self.n,self.e = len(pos),len(neg),len(edges)
        return result
