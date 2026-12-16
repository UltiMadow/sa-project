"""Optional, cumulative time limits for the linear part of adaptive ICE."""

from __future__ import annotations

from time import monotonic

from .ice import Budget, Counterexample, SearchStopped


PROFILES = {"full": None, "fixed": (3000,), "staged": (1000, 3000, 8000)}
MIN_FEEDBACK = 8


class LinearBudget(Budget):
    """Keep the original whole-run deadline and never restart a solver at a gate."""

    def __init__(self, timeout_ms: int, limits_ms: tuple[int, ...]):
        if (len(limits_ms) not in (1, 3) or any(type(x) is not int or x <= 0 for x in limits_ms)
                or any(a >= b for a, b in zip(limits_ms, limits_ms[1:]))):
            raise ValueError("linear limits must be one or three strictly increasing positive integers")
        super().__init__(timeout_ms)
        self.limits = limits_ms
        self.global_deadline = self.deadline
        self.linear_start: float | None = None
        self.feedback = 0
        self.inductive = 0
        self.decisions: list[dict] = []
        self.stop = ""

    def begin(self, start: float) -> None:
        if self.linear_start is not None:
            raise RuntimeError("cannot reset a running linear budget")
        self.linear_start = start
        self.deadline = min(self.global_deadline, start + self.limits[-1] / 1000)

    def observe(self, example: Counterexample, *, continued: bool = False) -> None:
        # verify() checks entry, preservation, exit in that order. An exit
        # example therefore certifies inductiveness, but not safety.
        if self.linear_start is not None:
            self.feedback += 1
            # Optional M4.2-A policy: the fitted base already earned progress.
            # Keep every failed check in the feedback count and in ICE history.
            self.inductive += int(example.phase == "exit" and not continued)

    def exclude_probe(self, seconds: float, wall_deadline: float, extra_ms: int = 0) -> None:
        """Charge an interleaved search to wall time, never to active proof time."""
        self.global_deadline = min(wall_deadline, self.global_deadline + seconds + extra_ms/1000)
        self.deadline = self.global_deadline
        if self.linear_start is not None:
            self.linear_start += seconds
            self.deadline = min(self.global_deadline, self.linear_start + self.limits[-1]/1000)

    def before_selection(self) -> None:
        """Soft gates apply only between rounds, never partway through a proof."""
        if self.linear_start is None:
            return
        self.remaining_ms()
        elapsed_ms = (monotonic() - self.linear_start) * 1000
        while len(self.decisions) < len(self.limits) - 1:
            index = len(self.decisions)
            checkpoint = self.limits[index]
            if elapsed_ms < checkpoint:
                break
            # Give expensive candidates one extra stage when evidence is scarce.
            required = index + int(self.feedback >= MIN_FEEDBACK)
            extend = self.inductive >= required
            self.decisions.append(dict(checkpoint_ms=checkpoint, elapsed_ms=round(elapsed_ms, 3),
                                       feedback=self.feedback, inductive=self.inductive,
                                       required=required, extend=extend))
            if not extend:
                self.stop = f"gate-{index + 1}"
                raise SearchStopped(f"linear checkpoint {index + 1}: insufficient inductive candidates")

    def stopped_reason(self, reason: str) -> str:
        if not self.stop and monotonic() >= self.deadline:
            if self.deadline < self.global_deadline:
                self.stop = "linear-limit"
                return "linear time budget exhausted"
            self.stop = "global-limit"
            return "time budget exhausted"
        return reason

    def statistics(self) -> dict:
        return dict(limits_ms=list(self.limits), entered=self.linear_start is not None,
                    feedback=self.feedback, inductive=self.inductive, decisions=self.decisions,
                    stop=self.stop)
