"""Finite-sample consistency of conjunctive classifiers using rejection masks."""

from .ice import Budget


def viable_mask(available: int, positives: list[int], negatives: list[int],
                implications: list[tuple[int, int]], budget: Budget) -> int | None:
    """Return all surviving conjuncts, or None if some negative cannot be excluded."""
    # Greatest possible set of conjuncts satisfying positive and implication samples.
    for mask in positives:
        available &= ~mask
    while True:
        budget.remaining_ms()
        previous = available
        for before, after in implications:
            if not before & available:
                available &= ~after
        if previous == available:
            break
    if any(not mask & available for mask in negatives):
        return None
    return available


def choose_helpers(available: int, positives: list[int], negatives: list[int],
                   implications: list[tuple[int, int]], budget: Budget) -> int | None:
    """A set bit means the corresponding pool predicate rejects the point.

    With fixed inductive K, points outside K are already excluded. On points in K,
    an extension accepts exactly when its selected mask misses the rejection mask.
    """
    available = viable_mask(available, positives, negatives, implications, budget)
    if available is None:
        return None

    # Extract a smaller conjunction. Each missing negative or broken implication
    # can be repaired by excluding its source using a still-available predicate.
    selected = 0
    while True:
        budget.remaining_ms()
        missing = [m for m in negatives if not selected & m]
        missing.extend(p for p, q in implications if selected & q and not selected & p)
        if not missing:
            return selected
        # Prefer a predicate covering more obligations. Ties favor the later
        # guard/syntax candidates over generic bounds in the original pool.
        choices = available & missing[0]
        best = score = 0
        while choices:
            bit = choices & -choices
            covered = sum(bool(m & bit) for m in missing)
            if covered >= score:
                best, score = bit, covered
            choices ^= bit
        assert best and not best & selected
        selected |= best
