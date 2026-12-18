"""Limited time loans for proof stages that keep making ICE progress."""

from collections import deque
from time import monotonic


class Refinement:
    """A rolling window of complete refinements, on the original wall clock."""

    def __init__(self, budget, ceiling, stats):
        self.budget = budget
        self.limit = min(ceiling, budget.deadline + 1.8)
        self.stats = stats
        self.seen = set()
        self.window = deque(maxlen=8)
        self.last = monotonic()

    def record(self, witness, rounds, cap):
        now = monotonic()
        self.window.append((witness not in self.seen, now-self.last))
        self.seen.add(witness)
        self.last = now
        fresh = sum(new for new,_ in self.window)
        mean = sum(cost for _,cost in self.window)/len(self.window)
        left = self.budget.deadline - now
        # Never revive an expired solver or spend a reserve on a repeated cycle.
        if left <= 0:
            return False
        if len(self.window) < 8 or fresh < 6:
            return rounds < cap
        if left < max(.25, 4*mean) and self.limit > self.budget.deadline:
            grant = min(self.limit-self.budget.deadline, max(.45, 12*mean))
            self.budget.deadline += grant
            self.stats["grant_ms"] = round(self.stats.get("grant_ms",0) + grant*1000,3)
            left += grant
        if rounds >= cap:
            if left < .100 + 2*mean:
                return False
            self.stats["extra_rounds"] = rounds-cap+1
        return True
