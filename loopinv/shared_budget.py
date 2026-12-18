"""Allocate extra time once across otherwise independent portfolio phases."""

from time import monotonic

from .reserve import TAIL


class SharedBudget:
    """All limits here are seconds. The outer deadline is never moved.

    A phase can extend a live slice more than once. Reserve only the increase
    and release the unused part at the end, before another phase can draw.
    """

    def __init__(self, wall):
        self.wall = wall
        self.limit = min(2.5, max(0., wall.deadline-wall.started)/4)
        self.granted = {}
        self.spent = {}
        self.active = None

    @property
    def remaining(self):
        pending = self.granted.get(self.active, 0.)
        return max(0., self.limit - sum(self.spent.values()) - pending)

    def reserve(self, phase, seconds):
        if phase in self.spent or self.active not in (None, phase):
            raise RuntimeError("overlapping or closed extra budget")
        seconds = max(0., min(seconds, self.remaining))
        if seconds:
            self.active = phase
            self.granted[phase] = self.granted.get(phase, 0.) + seconds
        return seconds

    def extend(self, phase, child, target, now):
        if not now < child.deadline:
            return
        end = min(target, self.wall.deadline-TAIL)
        child.deadline += self.reserve(phase, end-child.deadline)

    def finish(self, phase, elapsed_extra):
        if self.active == phase:
            self.spent[phase] = min(self.granted[phase], max(0., elapsed_extra))
            self.active = None

    def retry_ms(self, proposed, left, early, now, *, multiple):
        # Finishing an expensive prefix must not unlock a second large loan.
        if not early or not early["completed"] or early["elapsed_ms"] >= 350:
            return 0
        # Keep the location slice for tagged graphs or the next ICE tier.
        downstream = 4.0 if multiple else 3.0
        free = self.wall.deadline - now - TAIL - downstream
        ms = min(proposed, int(free*1000)-left, int(self.remaining*1000))
        if ms <= 0:
            return 0
        self.reserve("retry", ms/1000)
        return ms

    def report(self):
        def millis(times):
            return {k:round(1000*v, 3) for k,v in times.items()}
        return dict(limit_ms=round(1000*self.limit, 3), granted_ms=millis(self.granted),
                    spent_ms=millis(self.spent), remaining_ms=round(1000*self.remaining, 3))


def probe_prefix(search, bound, child, pool, start):
    """One continuation at most, close to depth 16 and with affordable recent steps."""
    baseline = child.deadline
    last = start
    recent = []
    for depth in range(bound+1):
        if depth:
            search.extend()
        points = search.probe(child)
        if points is not None:
            return points
        search.last_unsat = depth
        now = monotonic()
        recent.append(now-last)
        last = now
        left = bound-depth
        if (bound == 16 and 0 < left <= 3 and child.deadline == baseline
                and now < baseline and now-start >= .35):
            # Use the slowest of the last three depths. Never renew a timeout,
            # speculate on a costly final depth or restart the solver.
            estimate = 1.15 * max(recent[-3:]) * left
            if baseline < now+estimate <= baseline+.08:
                pool.extend("bmc", child, now+estimate, now)
    return None
