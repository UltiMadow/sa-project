"""One-way, bounded falsification probes between completed ICE refinements."""

from __future__ import annotations

from dataclasses import replace
from time import monotonic

import z3

from .acceleration import accelerated_bmc
from .bmc import Unrolling
from .graph import CounterexampleGraph
from .guided import guided_bmc
from .ice import Budget, Counterexample, SearchStopped
from .stages import LinearBudget
from .trace import TraceFound, certify

EARLY_BOUND = 16
EARLY_CAP_MS = 500
ICE_CAP_MS = 2000
PROBE_MS = 100
FIRST = 8
SECOND = 24
SHORT_BOUND = 64
POLICIES = ("schedule-fixed", "schedule")


def proof_limit(timeout_ms):
    return min(ICE_CAP_MS, max(1, timeout_ms // 4))


def isolated_loop(loop):
    """Keep fresh symbols and solver state out of the suspended ICE context."""
    ctx = z3.Context()
    return replace(loop, state=tuple(x.translate(ctx) for x in loop.state),
                   next_state=tuple(x.translate(ctx) for x in loop.next_state),
                   precondition=loop.precondition.translate(ctx), guard=loop.guard.translate(ctx),
                   transition=loop.transition.translate(ctx), postcondition=loop.postcondition.translate(ctx),
                   explicit_exit=None if loop.explicit_exit is None else loop.explicit_exit.translate(ctx))


class Interleaver:
    """Each attempt observes an immutable prefix. A miss leaves the learner intact."""

    def __init__(self, wall: Budget, timeout_ms: int, max_depth: int | None, *, elastic: bool = True):
        self.wall = wall
        self.max_depth = max_depth
        self.slice_ms = min(PROBE_MS, timeout_ms // 40)
        self.extension_ms = proof_limit(timeout_ms) if elastic else 0
        self.events = []
        self.winner = None
        self.paused = 0.0
        self.frontier = None
        self.next_sample = FIRST
        self.probe_loop = None
        self.early_ms = 0
        self.reserve_replay = False
        self.prefix_budget = False
        self.deep = False
        self.long_probe = False
        self.paced = False
        self.prefix_search = None
        self.shared = None
        self.early_event = None

    def enable_early(self, timeout_ms):
        self.early_ms = min(EARLY_CAP_MS, timeout_ms // 16)

    def before_pool(self, loop, proof: LinearBudget) -> dict | None:
        """Try a bounded exact-depth refutation after whole-formula guesses.

        Keep this event separate from the two feedback probes. On a miss, the
        ICE time budget resumes, but no work is refunded to the wall budget.
        """
        if not self.early_ms or self.early_event is not None:
            return None
        proof.remaining_ms()
        bound = EARLY_BOUND if self.max_depth is None else min(self.max_depth, EARLY_BOUND)
        start = monotonic()
        child = Budget(self.early_ms)
        child.deadline = min(child.deadline, (self.wall.deadline + start)/2)
        original = child.deadline
        pacing = {}
        reason, trace, replay = "depth bound exhausted", None, 0.0
        try:
            self.probe_loop = isolated_loop(loop)
            if self.shared is not None:
                from .shared_budget import probe_prefix
                points = probe_prefix(Unrolling(self.probe_loop), bound, child, self.shared, start)
            elif self.prefix_budget:
                from .headroom import early_search
                points = early_search(Unrolling(self.probe_loop), bound, child, self.wall, start)
            else:
                search = Unrolling(self.probe_loop)
                if self.deep:
                    self.prefix_search = search
                if self.paced:
                    from .steady import prefix
                    points = prefix(search,bound,child,start,pacing)
                else:
                    points = search.search(bound, child)
            if points is not None:
                check = monotonic()
                if self.reserve_replay and check < child.deadline:
                    # A concrete candidate may finish replay. No extra BMC depths.
                    replay_cap = .40 if self.prefix_budget else .20
                    target = min(check+replay_cap, (self.wall.deadline+start)/2)
                    if self.shared is not None:
                        self.shared.extend("bmc", child, target, check)
                    else:
                        child.deadline = max(child.deadline, target)
                try:
                    trace = certify(loop, points, "bmc", child)
                finally:
                    replay = (monotonic()-check)*1000
                reason = "verified error trace"
        except (SearchStopped, ValueError) as exc:
            reason = str(exc)
        end = monotonic()
        if end > child.deadline:
            trace, reason = None, "slice expired"
        guesses = []
        completed = bound == EARLY_BOUND and reason == "depth bound exhausted"
        if self.deep and trace is None and self.probe_loop is not None:
            from .deep_probe import probe
            child.deadline = self.wall.deadline
            trace = probe(self.probe_loop,self.max_depth,child,guesses,long_probe=self.long_probe)
            replay += sum(item.get("replay_ms",0) for item in guesses)
            end = monotonic()
            if end > child.deadline:
                trace = None
            if trace:
                reason = "verified long error trace"
        if self.shared is not None:
            self.shared.finish("bmc", end-original)
        duration = end-start
        self.paused += duration
        proof.exclude_probe(duration, self.wall.deadline)
        self.early_event = dict(kind="early-bmc", samples=0, bound=bound, extra_ice_ms=0,
                                prefix=0, suffix=0, elapsed_ms=round(duration*1000, 3),
                                queries=sum(child.queries.values()), replay_ms=replay,
                                completed=completed,
                                via="bmc" if trace else "none", reason=reason)
        self.early_event.update(pacing)
        if self.deep:
            self.early_event.update(guesses=guesses, last_unsat=self.prefix_search.last_unsat
                                    if self.prefix_search is not None else -1)
        return trace

    def after_refine(self, loop, history: tuple[Counterexample, ...], proof: LinearBudget) -> bool:
        """Return true only when the independent search has already certified a trace."""
        proof.remaining_ms()
        graph = CounterexampleGraph(history)
        path = graph.complete()
        if path and (self.max_depth is None or len(path)-1 <= self.max_depth):
            raise TraceFound(path, "ice-graph")
        if not self.slice_ms or len(self.events) >= 2 or len(history) < self.next_sample:
            return False
        stats = graph.statistics()
        if not (stats["longest_prefix"] or stats["longest_suffix"]):
            return False
        frontier = (frozenset(graph.forward), frozenset(graph.backward))
        if frontier == self.frontier:
            return False
        self.frontier = frontier
        self.next_sample = max(SECOND, len(history) + FIRST)
        # Reserve half the remaining wall time even if a previous solver overran.
        start = monotonic()
        child = Budget(self.slice_ms)
        child.deadline = min(start + self.slice_ms/1000, (start+self.wall.deadline)/2)
        if child.deadline <= start:
            return False
        if self.probe_loop is None:
            self.probe_loop = isolated_loop(loop)
        bound = self.max_depth
        if not self.events:
            kind = "accelerate"
            result = accelerated_bmc(self.probe_loop, history, max_depth=bound, fallback=False, budget=child)
        else:
            kind = "relation"
            bound = SHORT_BOUND if bound is None else min(SHORT_BOUND, bound)
            result = guided_bmc(self.probe_loop, history, kind, max_depth=bound, budget=child)
        end = monotonic()
        duration = end - start
        self.paused += duration
        hit = result["status"] == "VIOLATED" and end <= child.deadline
        # Two unsuccessful attempts justify one more proof slice, never a restart.
        # This is only a resource decision: neither miss implies safety.
        extra = self.extension_ms if len(self.events) == 1 and not hit else 0
        proof.exclude_probe(duration, self.wall.deadline, extra)
        self.events.append(dict(kind=kind, samples=len(history), bound=bound,
                                extra_ice_ms=extra,
                                prefix=stats["longest_prefix"], suffix=stats["longest_suffix"],
                                elapsed_ms=round(duration*1000, 3), queries=sum(child.queries.values()),
                                replay_ms=result["replay_ms"], via=result["via"] if hit else "none",
                                reason=result["reason"] if end <= child.deadline else "slice expired"))
        if hit:
            self.winner = result
        return hit
