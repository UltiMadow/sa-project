"""Progress-limited continuation for the two late ICE learners."""

from collections import deque
from statistics import median
from time import monotonic

from .reserve import CHECK, FALLBACK, TAIL, WINDOW, ReservedRefinement

BLOCK = 32
EXTRA = 128


class ElasticRefinement(ReservedRefinement):
    """Spend only live time, retaining the original parent and trace deadlines."""

    extra_limit = EXTRA

    def __init__(self, budget, ceiling, stats, phase, removed=0):
        super().__init__(budget, ceiling, stats, phase=phase)
        self.removed = removed
        self.candidates = deque(maxlen=WINDOW)
        self.granted = 0
        self.progress_ceiling = None

    def allow_progress(self,wall,parent=None):
        """Only an active block may borrow this reserve. Never extend the wall."""
        self.extra_limit = 2*EXTRA
        end = wall.deadline-.95
        if parent is not None:
            end = min(end,parent.deadline-.45)
        self.progress_ceiling = max(self.ceiling,end)

    @classmethod
    def context(cls, budget, parent, stats):
        return cls(budget, min(parent.deadline-FALLBACK, budget.deadline+3.), stats, "context")

    @classmethod
    def location(cls, budget, wall, stats, multiple, removed):
        ceiling = min(wall.deadline-TAIL, budget.deadline+2.25) if multiple else budget.deadline
        return cls(budget, ceiling, stats, "location", removed)

    def candidate(self, fingerprint):
        # Structure is only a scheduling signal. A collision cannot certify anything.
        self.candidates.append(fingerprint)

    def record(self, witness, rounds, cap):
        now = monotonic()
        self.recent.append((witness not in self.seen, now-self.last))
        self.seen.add(witness)
        self.last = now
        left = self.budget.deadline-now
        if left <= 0 or rounds >= 2*cap+self.extra_limit:
            self.stats["refinement_stop"] = "time" if left <= 0 else "round cap"
            return False
        if len(self.recent) < WINDOW or sum(fresh for fresh,_ in self.recent) < 6:
            if rounds >= cap:
                self.stats["refinement_stop"] = "repeated witnesses"
            return rounds < cap
        if (self.progress_ceiling is not None and rounds>=cap
                and len(set(self.candidates))>=6 and self.progress_ceiling>self.ceiling):
            self.ceiling = self.progress_ceiling
            self.stats["progress_at"] = rounds
        cost = median(t for _,t in self.recent)
        if rounds >= 2*cap+self.granted:
            if len(set(self.candidates)) < 6:
                self.stats["refinement_stop"] = "repeated candidates"
                return False
            # Grant one block at a time. Do not start a new one at the deadline.
            available = max(self.ceiling, self.budget.deadline)-now
            if available < CHECK + 4*cost:
                self.stats["refinement_stop"] = "insufficient time"
                return False
            self.granted += BLOCK
            self.stats["block_rounds"] = self.granted
        if left < CHECK + 8*cost or (rounds >= 2*cap and rounds % BLOCK == 0):
            self._ensure(now, CHECK + min(.75, max(.25, BLOCK*cost)))
        if rounds >= cap:
            if self.budget.deadline-now < CHECK+2*cost:
                self.stats["refinement_stop"] = "insufficient time"
                return False
            self.stats["extra_rounds"] = rounds-cap+1
        return True

    def checking(self):
        # The relation model restores eliminated vertices before checking every
        # original edge. A disjunctive model also needs more serialization time.
        seconds = .50
        if self.phase == "location":
            seconds = min(1.25, seconds + .025*self.removed +
                          (.25 if self.stats.get("local_pairs") else 0.))
        now = monotonic()
        self._ensure(now, seconds)
        self.stats["check_left_ms"] = round(1000*(self.budget.deadline-now), 3)
