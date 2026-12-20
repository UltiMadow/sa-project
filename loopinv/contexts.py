"""ICE with one lazily activated numeric abstraction per observed Boolean context."""

from __future__ import annotations

from bisect import bisect_left
from itertools import combinations
from time import monotonic

import z3

from .ice import Budget, SearchStopped
from .ranked import certificate, witness
from .synthesis import state_values

REASON = "Boolean contexts verified all three conditions"
MAX_BITS = 8
MAX_REGIONS = 48
ROUNDS = 192


def choose_bits(slots, history):
    """Prefer bits separating positive and negative points, then changing bits."""
    if len(slots) <= MAX_BITS:
        return tuple(slots)
    pos = [e.state for e in history if e.phase == "initialization"]
    neg = [e.state for e in history if e.phase == "exit"]
    edges = [(e.state,e.next_state) for e in history if e.next_state is not None]

    def rank(i):
        return (abs(len(neg)*sum(x[i] for x in pos) - len(pos)*sum(x[i] for x in neg)),
                sum(x[i] != y[i] for x,y in edges))

    return tuple(sorted(slots, key=rank, reverse=True)[:MAX_BITS])


class Regions:
    """Join integer points by rounding bounds outwards in a finite zone domain.

    Missing contexts denote false. An existing region only grows, so a source
    admitted by the current hypothesis stays admitted in this refinement.
    """

    def __init__(self, loop, history, *, cache_atoms=False):
        self.bits = choose_bits(loop.bool_slots, history)
        ints = [i for i in range(len(loop.state)) if i not in loop.bool_slots][:10]
        self.axes = list(combinations([*ints, None], 2))
        cuts = set(sorted(loop.constants, key=lambda c: (abs(c),c))[:8]) | {0, 1}
        self.cuts = sorted(cuts | {-v for v in cuts})
        self.levels = {}
        self.terms = {}
        self.frames = (loop.state, loop.next_state)
        self.exprs = []
        for state in self.frames:
            values = [state[i] if j is None else state[i]-state[j] for i,j in self.axes]
            self.exprs.append([t for v in values for t in (v,-v)])

        # Separate caches for x and x'. The axes, cuts and variables are fixed
        # for this region bank, and no Z3 objects escape to a later search.
        self.atoms = None
        if cache_atoms:
            self.atoms = [({}, [[None]*len(self.cuts) for _ in xs]) for xs in self.exprs]

    def key(self, point):
        return tuple(point[i] for i in self.bits)

    def vector(self, point):
        values = (point[i] if j is None else point[i]-point[j] for i,j in self.axes)
        return tuple(bisect_left(self.cuts,t) for v in values for t in (v,-v))

    def includes(self, point):
        levels = self.levels.get(self.key(point))
        return levels is not None and all(x <= y for x,y in zip(self.vector(point), levels))

    def admit(self, point):
        key = self.key(point)
        new = self.vector(point)
        if key in self.levels:
            old = self.levels[key]
            new = tuple(map(max,old,new))
            if new == old:
                return False
        elif len(self.levels) >= getattr(self, "capacity", MAX_REGIONS):
            raise SearchStopped("Boolean region limit")
        self.levels[key] = new
        self.terms.pop(key,None)
        return True

    def seed(self, history, budget, provenance=None):
        # Do not treat arbitrary implication targets as reachable.
        for index, e in enumerate(history):
            if e.phase == "initialization":
                changed = self.admit(e.state)
                if provenance is not None:
                    provenance.add("seed-init", index, None, e.state, changed)
        pending = [(i,e) for i,e in enumerate(history) if e.next_state is not None]
        while pending:
            budget.remaining_ms()
            rest = []
            for index,e in pending:
                if self.includes(e.state):
                    changed = self.admit(e.next_state)
                    if provenance is not None:
                        provenance.add("seed-step", index, e.state, e.next_state, changed)
                else:
                    rest.append((index,e))
            if len(rest) == len(pending):
                break
            pending = rest
        for index,e in enumerate(history):
            if e.phase == "exit" and self.includes(e.state):
                if provenance is not None:
                    provenance.hit("seed-exit", index, e.state)
                return False
        return True

    def _encode(self, frame, key, vector):
        state, exprs = self.frames[frame], self.exprs[frame]
        if self.atoms is None:
            guard = [state[i] == value for i,value in zip(self.bits,key)]
            body = [x <= self.cuts[k] for x,k in zip(exprs,vector) if k < len(self.cuts)]
            return z3.And(*guard,*body)

        # Keep the exact order and shape of the uncached conjunction. A
        # weakened region still rebuilds its conjunction, dropping stale bounds.
        guards, limits = self.atoms[frame]
        parts = []
        for bit in zip(self.bits,key):
            if bit not in guards:
                i,value = bit
                guards[bit] = state[i] == value
            parts.append(guards[bit])
        for x,row,k in zip(exprs,limits,vector):
            if k == len(self.cuts):  # no finite upper bound
                continue
            if row[k] is None:
                row[k] = x <= self.cuts[k]
            parts.append(row[k])
        return z3.And(*parts)

    def formulas(self, budget):
        for key, vector in self.levels.items():
            if key in self.terms:
                continue
            budget.remaining_ms()
            self.terms[key] = (self._encode(0,key,vector),self._encode(1,key,vector))
        return tuple(z3.Or(*(pair[i] for pair in self.terms.values())) if self.terms
                     else z3.BoolVal(False) for i in (0,1))


def refine(loop, history, budget, stats, progress=None, *, cache_certificate=False, cache_atoms=False,
           provenance=None, regions=None, capture_final=False, max_rounds=None):
    restarting = regions is not None
    regions = regions if regions is not None else Regions(loop,history,cache_atoms=cache_atoms)
    if hasattr(progress, "capacity"):
        regions.capacity = progress.capacity
        regions.factor = True
    stats.update(bits=regions.bits, rounds=0, regions=0)
    if provenance is not None:
        provenance.begin(loop, regions)
    if not regions.seed(history,budget,provenance):
        stats["stop"] = "negative included"
        return None
    init, step, bad = z3.Solver(), z3.Solver(), z3.Solver()
    init.add(loop.precondition)
    step.add(loop.guard,loop.transition)
    bad.add(loop.exit_condition,z3.Not(loop.postcondition))
    initialized = False
    extra = getattr(progress, "extra_limit", 0)
    for i in range((max_rounds or ROUNDS) if progress is None else 2*ROUNDS+extra):
        budget.remaining_ms()
        now, later = regions.formulas(budget)
        stats.update(regions=len(regions.levels), rounds=i+1)
        # Monotone weakening preserves initialization once it holds.
        model = None if initialized else witness(init,budget,z3.Not(now))
        state = loop.state
        if model is None:
            initialized = True
            if i % 8 == 0:
                unsafe = witness(bad,budget,now)
                if unsafe is not None:
                    if provenance is not None:
                        provenance.hit("exit", i+1, state_values(unsafe,loop.state))
                    stats["stop"] = "unsafe abstraction"
                    return None
            model = witness(step,budget,now,z3.Not(later))
            if model is None:
                if (restarting or capture_final) and i%8 and provenance is not None:
                    unsafe = witness(bad,budget,now)
                    if unsafe is not None:
                        provenance.hit("exit", i+1, state_values(unsafe,loop.state))
                        stats["stop"] = "unsafe abstraction"
                        return None
                if progress is not None and hasattr(progress, "checking"):
                    progress.checking()
                if getattr(regions, "factor", False) and len(regions.levels) >= 32:
                    from .context_flow import factored
                    now = factored((a for a, _ in regions.terms.values()), budget, stats)
                _, text = certificate(loop,now,budget,memoize=cache_certificate)
                stats["stop"] = "proved"
                return REASON,text
            state = loop.next_state
        point = state_values(model,state)
        if (hasattr(progress, "capacity") and len(regions.levels) >= regions.capacity
                and regions.key(point) not in regions.levels):
            regions.capacity = progress.expand()
        if not regions.admit(point):
            raise SearchStopped("unchanged region")
        if provenance is not None:
            source = state_values(model, loop.state) if initialized else None
            provenance.add("step" if initialized else "init", i+1, source, point, True)
        if extra:
            progress.candidate(now.hash())
        if progress is not None and not progress.record(point, i+1, ROUNDS):
            break
    stats["stop"] = "round limit"
    return None


def attempt(loop, history, parent, stats, *, adaptive=False, protected_wall=None, shared=None, extend=False,
            cache_certificate=False, cache_atoms=False, provenance=None, capture_final=False, progress_budget=False, flowing=False):
    """A bounded trial. Its abstract successors never become global facts."""
    start = monotonic()
    budget = Budget(1350)
    budget.deadline = min(budget.deadline,start+.36*(parent.deadline-start))
    try:
        progress = None
        if extend and protected_wall is not None:
            from .elastic import ElasticRefinement
            if flowing:
                from .context_flow import ContextFlow
                progress = ContextFlow.start(budget, parent, protected_wall, stats)
            else:
                progress = ElasticRefinement.context(budget, parent, stats)
            if progress_budget:
                progress.allow_progress(protected_wall,parent)
        elif protected_wall is not None:
            from .reserve import ReservedRefinement
            progress = ReservedRefinement.context(budget, parent, stats, shared)
        elif adaptive:
            from .progress import Refinement
            progress = Refinement(budget, parent.deadline-.8, stats)
        return refine(loop,history,budget,stats,progress,cache_certificate=cache_certificate,
                      cache_atoms=cache_atoms, provenance=provenance,capture_final=capture_final)
    except (SearchStopped, ValueError, z3.Z3Exception, RecursionError) as exc:
        stats["stop"] = str(exc)[:120]
        return None
    finally:
        if protected_wall is not None and progress is not None:
            if stats.get("stop") != "proved":
                # The parent only compensates consumed child time, not a second loan.
                progress.protect_fallback(parent, protected_wall)
            progress.finish()
        stats["elapsed_ms"] = round(1000*(monotonic()-start),3)
        for phase,count in budget.queries.items():
            parent.queries[phase] += count
