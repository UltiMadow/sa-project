"""Selective ICE extensions within the original absolute wall deadline."""

from __future__ import annotations

from collections import deque
from statistics import median
from time import monotonic

# Seconds. These reserves constrain extensions, never shorten a C time slice.
TAIL = 1.50
FALLBACK = 1.00
CHECK = .15
WINDOW = 8


class ReservedRefinement:
    """Renew only a producing learner, accounting for its downstream work.

    Round headroom and wall time are independent. At a checkpoint estimate the
    cost of another block using a median so a slow outlier does not justify a
    large payout. A confirmed candidate may request time for its final checks.
    """

    def __init__(self, budget, ceiling, stats, shared=None, phase=None):
        self.shared = shared
        self.phase = phase
        self.budget = budget
        self.initial = budget.deadline
        self.ceiling = ceiling
        self.stats = stats
        self.seen = set()
        self.recent = deque(maxlen=WINDOW)
        self.last = monotonic()

    @classmethod
    def context(cls, budget, parent, stats, shared=None):
        return cls(budget, min(parent.deadline-FALLBACK, budget.deadline+2.1), stats, shared, "context")

    @classmethod
    def location(cls, budget, wall, stats, multiple, shared=None):
        # A single-relation graph has a second arithmetic search after masks.
        # Reuse spare rounds there, without extending the location deadline.
        ceiling = min(wall.deadline-TAIL, budget.deadline+1.5) if multiple else budget.deadline
        return cls(budget, ceiling, stats, shared, "location")

    def _ensure(self, now, seconds):
        end = min(self.ceiling, now+seconds)
        if now < self.budget.deadline < end:
            if self.shared is not None:
                self.shared.extend(self.phase, self.budget, end, now)
            else:
                self.budget.deadline = end
            self.stats["grant_ms"] = round((self.budget.deadline-self.initial)*1000, 3)

    def finish(self):
        if self.shared is not None:
            self.shared.finish(self.phase, monotonic()-self.initial)

    def record(self, witness, rounds, cap):
        now = monotonic()
        self.recent.append((witness not in self.seen, now-self.last))
        self.seen.add(witness)
        self.last = now
        left = self.budget.deadline-now
        if left <= 0 or rounds >= 2*cap:
            return False
        if len(self.recent) < WINDOW or sum(new for new,_ in self.recent) < 6:
            return rounds < cap
        cost = median(t for _,t in self.recent)
        if left < CHECK + 8*cost:
            self._ensure(now, CHECK + min(.75, max(.25, 32*cost)))
        if rounds >= cap:
            if self.budget.deadline-now < CHECK+2*cost:
                return False
            self.stats["extra_rounds"] = rounds-cap+1
        return True

    def checking(self):
        self._ensure(monotonic(), .50)

    def protect_fallback(self, parent, wall):
        """Compensate only the time actually used beyond C's context slice.

        The parent encloses the child. If the context is unsuccessful, avoid
        subtracting a full theoretical loan from the fallback or charging both
        extensions to the tail. An expired parent cannot be revived.
        """
        now = monotonic()
        spent = min(now,self.budget.deadline)-self.initial
        if spent > 0 and now < parent.deadline:
            grant = min(spent, wall.deadline-TAIL-parent.deadline)
            if grant > 0:
                parent.deadline += grant
                self.stats["fallback_ms"] = round(grant*1000, 3)
