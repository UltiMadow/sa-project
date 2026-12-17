"""On-demand ICE clauses over the existing guard and integer comparison columns."""

from __future__ import annotations

from time import monotonic

import z3

from .guarded import GuardedSearch, MAX_CLAUSES
from .ice import Budget, Disjunction, SearchStopped
from .synthesis import obligations, verify

CONTINUED = "continued guard search verified all three conditions"
BOOLEAN = "Boolean pairs verified all three conditions"
ARITHMETIC = "arithmetic disjunctions verified all three conditions"
MAX_EXTRA_ROUNDS = 384


def indices(mask):
    while mask:
        bit = mask & -mask
        yield bit.bit_length()-1
        mask ^= bit


class Separators:
    """Rows of a virtual pair matrix. Each row stores possible right operands.

    Row -1 holds the original columns. A pair can exclude a point iff both
    operands reject it. Drop any pair that excludes a required point. A row is
    computed only if its left operand rejects an outstanding obligation.
    """

    def __init__(self, bank, arithmetic, budget):
        self.bank = bank
        self.arithmetic = arithmetic
        self.budget = budget
        self.required = list(dict.fromkeys(bank.positives))
        self.bits = (1 << bank.prefix)-1
        self.numbers = ((1 << bank.block)-1) << bank.prefix
        self.full = (1 << bank.levels[-1])-1
        self.rows = {}
        self.visited = 0

    def partners(self, left):
        b = self.bank
        if left == -1:
            return self.full
        if left < b.prefix:
            # An earlier bit can pair with a later bit, or with the later
            # bit guarding a comparison. Never repeat the same guard.
            start = 2*(left//2+1)
            skip = b.prefix + (1+start)*b.block
            return (self.bits & (-1 << start)) | (self.full & (-1 << skip))
        # Distinct directions only. Bounds on the same axis are nested.
        n = len(b.constants)
        start = b.prefix + ((left-b.prefix)//n+1)*n
        return self.numbers & (-1 << start)

    def viable(self, left):
        if left not in self.rows:
            self.budget.remaining_ms()
            self.visited += 1
            live = self.partners(left)
            for p in self.required:
                if left == -1 or p >> left & 1:
                    live &= ~p
                    if not live:
                        break
            self.rows[left] = live
        return self.rows[left]

    def options(self, target):
        # Keep the old language first, then prefer simple Boolean relationships.
        if self.viable(-1) & target:
            return -1, self.rows[-1] & target
        for left in indices(self.bits & target):
            choices = self.viable(left) & target
            if choices:
                return left, choices
        if self.arithmetic:
            for left in indices(self.numbers & target):
                choices = self.viable(left) & target
                if choices:
                    return left, choices
        return -1, 0

    def close(self):
        # If no remaining clause excludes p, every consistent conjunction
        # accepts it. Therefore p => q forces q. Cached rows shrink monotonically.
        seen = set(self.required)
        while True:
            self.budget.remaining_ms()
            changed = False
            for p, q in self.bank.edges:
                if q in seen or self.options(p)[1]:
                    continue
                self.required.append(q)
                seen.add(q)
                changed = True
                for left, live in self.rows.items():
                    if left == -1 or q >> left & 1:
                        self.rows[left] = live & ~q
            if not changed:
                return all(self.options(p)[1] for p in self.bank.negatives)

    def select(self):
        if not self.close():
            return None
        # A selected row is represented by a mask of its selected partners.
        selected = {}

        def rejected(p):
            return any((left == -1 or p >> left & 1) and p & mask for left, mask in selected.items())

        for _ in range(MAX_CLAUSES+1):
            self.budget.remaining_ms()
            missing = [p for p in self.bank.negatives if not rejected(p)]
            missing.extend(p for p, q in self.bank.edges if not rejected(p) and rejected(q))
            if not missing:
                return [(left, right) for left, mask in selected.items() for right in indices(mask)]
            left, choices = self.options(missing[0])
            if not choices:
                return None
            for p in missing[1:]:
                if left == -1 or p >> left & 1:
                    choices = choices & p or choices
            for p, q in self.bank.edges:
                if (left == -1 or q >> left & 1) and not rejected(p):
                    before = p if left == -1 or p >> left & 1 else 0
                    choices = choices & (before | ~q) or choices
            selected[left] = selected.get(left, 0) | (choices & -choices)
        return None

    def decode(self, pair):
        left, right = pair
        item = self.bank.decode(right)
        return item if left == -1 else Disjunction(self.bank.decode(left), item)


def learn(loop, bank, history, arithmetic, budget, stats, *, incremental=None):
    """Resume E's masks, escalating only when the previous tier cannot fit."""
    expanded = False
    numeric = not bank.bits
    for _ in range(MAX_EXTRA_ROUNDS):
        budget.remaining_ms()
        reason = CONTINUED
        if not expanded:
            candidate = bank.select(history, budget)
            if candidate is None:
                expanded = True
        if expanded:
            bank.observe(history, budget)
            while True:
                engine = Separators(bank, numeric, budget)
                selected = engine.select()
                stats["rows_scanned"] += engine.visited
                if selected is not None:
                    break
                if numeric or not arithmetic:
                    return None
                numeric = True
            stats["expanded_rounds"] += 1
            bool_pairs = sum(0 <= i < bank.prefix and j < bank.prefix for i, j in selected)
            doubles = sum(0 <= i < bank.prefix <= j for i, j in selected)
            comparisons = sum(i >= bank.prefix for i, _ in selected)
            stats.update(boolean_pairs=bool_pairs, double_guards=doubles, arithmetic_pairs=comparisons)
            if comparisons:
                reason = ARITHMETIC
            elif bool_pairs or doubles:
                reason = BOOLEAN
            candidate = tuple(engine.decode(pair) for pair in selected)
        stats["rounds"] += 1
        if incremental is not None and not expanded:
            example = incremental.verify(candidate, budget)
        else:
            example = verify(loop, obligations(loop, candidate), budget)
        if example is None:
            return reason, " and ".join(c.display(loop.names) for c in candidate) or "True"
        history.append(example)
    return None


def attempt(loop, first, arithmetic, wall, *, ranked=None, stable=False):
    """Leave time for trace completion and final checking on the original CHCs."""
    if (len(loop.relation_arities) != 1 or not loop.relation_arities[0]
            or not (loop.bool_slots or arithmetic)):
        return None, {}, ()
    started = monotonic()
    left = wall.deadline-started
    if left < .25:
        return None, {}, ()
    budget = Budget(1)
    budget.deadline = started + min(5.5, .70*left)
    history = list(first.history)
    stats = dict(rounds=0, rows_scanned=0, expanded_rounds=0, boolean_pairs=0,
                 double_guards=0, arithmetic_pairs=0, seed_samples=len(history))
    result = None
    try:
        if ranked is not None and loop.bool_slots:
            from .ranked import attempt as focus
            stats["focus"] = {}
            result = focus(loop, history, ranked, budget, stats["focus"])
            stats["rounds"] += stats["focus"].get("rounds", 0)
        if result is None:
            atoms, post = first.guard_basis
            if stable and loop.bool_slots:
                from .stability import GrowingSearch, IncrementalChecks
                bank = GrowingSearch(loop, atoms, budget, post)
                result = learn(loop, bank, history, arithmetic, budget, stats,
                               incremental=IncrementalChecks(loop))
            else:
                bank = GuardedSearch(loop, atoms, budget, post)
                result = learn(loop, bank, history, arithmetic, budget, stats)
        stats["stop"] = "proved" if result else "no hypothesis or round limit"
    except (SearchStopped, ValueError, z3.Z3Exception) as exc:
        stats["stop"] = str(exc)[:120]
    stats["elapsed_ms"] = round((monotonic()-started)*1000, 3)
    stats["queries"] = sum(budget.queries.values())
    return result, stats, tuple(history[len(first.history):])
