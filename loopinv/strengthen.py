"""Try strengthening an inductive conjunction with existing predicates before refitting."""

from __future__ import annotations

from .ice import Budget, Candidate, Counterexample, Disjunction
from .linear import LinearIceSearch
from .masks import choose_helpers

# Keep room for ordinary coefficient search, even if we keep seeing new exit points.
MAX_PER_ATTEMPT = 8
MAX_EXTRA_ROUNDS = 16


class StrengtheningSearch(LinearIceSearch):
    """Only an exit counterexample certifies the whole last candidate as inductive."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.base: tuple[Candidate, ...] = ()
        self.last: tuple[Candidate, ...] = ()
        self.masks: dict[tuple[int, ...], int] = {}
        self.attempts = self.extra_rounds = self.current_rounds = 0
        self.exhausted = self.capped = 0

    def refine(self, example: Counterexample) -> None:
        # All feedback also reaches the ordinary optimizer, even during strengthening.
        super().refine(example)
        if self.started is not None and example.phase == "exit" and self.last:
            if not self.base:
                if self.extra_rounds >= MAX_EXTRA_ROUNDS:
                    return
                self.attempts += 1
                self.current_rounds = 0
            # Never assume that an individual conjunct is independently inductive.
            self.base = self.last

    def rejection_mask(self, point: tuple[int, ...]) -> int:
        if point not in self.masks:
            self.masks[point] = sum(1 << i for i, pred in enumerate(self.pool) if not pred.holds(point))
        return self.masks[point]

    def extension(self, budget: Budget) -> tuple[Candidate, ...] | None:
        positives, negatives, implications = [], [], []
        for example in self.history:
            budget.remaining_ms()
            if not all(p.holds(example.state) for p in self.base):
                continue  # K already rejects this negative or implication source.
            before = self.rejection_mask(example.state)
            if example.phase == "initialization":
                positives.append(before)
            elif example.next_state is not None:
                # Inductiveness of K guarantees this successor is in K too.
                implications.append((before, self.rejection_mask(example.next_state)))
            else:
                negatives.append(before)
        mask = choose_helpers((1 << len(self.pool)) - 1, positives, negatives, implications, budget)
        if not mask:
            return None
        extended = self.base + tuple(p for i, p in enumerate(self.pool) if mask & (1 << i))
        if self.phase_choices and sum(isinstance(p, Disjunction) for p in extended) > self.limit:
            return None
        return extended

    def select(self, budget: Budget) -> tuple[Candidate, ...] | None:
        if self.base:
            if self.current_rounds >= MAX_PER_ATTEMPT or self.extra_rounds >= MAX_EXTRA_ROUNDS:
                self.capped += 1
            else:
                candidate = self.extension(budget)
                if candidate is not None:
                    self.current_rounds += 1
                    self.extra_rounds += 1
                    self.linear_rounds += 1
                    self.last = candidate
                    return candidate
                self.exhausted += 1
            # No changes to slots, symbolic clauses, objectives or the original budget.
            self.base = ()
        candidate = super().select(budget)
        self.last = candidate or ()
        return candidate

    def linear_statistics(self, budget: Budget) -> dict:
        return dict(super().linear_statistics(budget), attempts=self.attempts,
                    extra_rounds=self.extra_rounds, exhausted=self.exhausted, capped=self.capped)
