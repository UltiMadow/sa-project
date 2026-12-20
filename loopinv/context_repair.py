"""Counterexample-driven refinements of a single Boolean context learner.

Only facts and conditional edges cross a restart. All branch predicates are
features of the partition, never assertions about reachable states.
"""
from time import monotonic

import z3

from . import contexts, steady
from .delta_partition import DeltaPartitioned
from .ice import Budget, Counterexample, SearchStopped
from .provenance import History, Recorder
from .separators import Bound, Clause


def conflicts(history, budget):
    """Walk backwards until a joined region, skipping exact support matches."""
    for link in reversed(history.path()):
        budget.remaining_ms()
        points = history.supports(link, at_use=True)
        if points and link.demand not in points:
            yield sorted(points), link.demand


def choose(bank, points, demand):
    """Prefer an omitted control, then the old cut covering most support."""
    for i in sorted(set(bank.loop.bool_slots)-set(bank.bits)):
        if any(p[i] != demand[i] for p in points):
            return Clause((Bound(i, None, 0),), "bit")
    # Local splits continue to use the original unary/difference columns.
    target = bank.vector(demand)[:2*len(bank.axes)]
    vectors = [bank.vector(p) for p in points]
    count, k = max(((sum(v[j]<n for v in vectors), j) for j,n in enumerate(target) if n),
                   default=(0,0))
    if count:
        a, b = bank.axes[k//2]
        if k%2:
            a,b = b,a
        return Clause((Bound(a,b,bank.cuts[target[k]-1]),), "existing")
    return None


def seeds(history):
    examples = [Counterexample("initialization", e.point) if e.source is None
                else Counterexample("preservation", e.source, e.point) for e in history.events]
    examples.append(Counterexample("exit", history.bad))
    return examples


def retry(loop, bank, examples, budget, stats):
    rec, stage = Recorder(), {}
    try:
        proof = contexts.refine(loop, examples, budget, stage, provenance=rec,
                                cache_certificate=True, cache_atoms=True, regions=bank.reset(),
                                max_rounds=1024)
    finally:
        stats["rounds"] += stage.get("rounds",0)
    stats["halt"] = stage["stop"]
    return proof, rec.log


def repair(loop, log, budget, stats, profile):
    bits, splits = tuple(log["bits"]), {}
    bank = DeltaPartitioned(loop, bits, splits, stats)
    bank.capacity, bank.factor = 208, True
    stats.update(restarts=0, rounds=0, cuts=[])
    if profile != "context-split":
        from .context_axes import expand
        history = History(loop, log, bank=bank)
        failures = list(conflicts(history,budget))
        wider = expand(history, failures, budget, stats)
        if profile in steady.PROFILES and steady.prefer_splits(loop, stats):
            stats["split_first"] = True
            wider = None
        elif profile in ("context-affine", *steady.PROFILES) and (wider is None or not stats["axes"]):
            from .context_affine import augment
            # On small domains let a cheap threshold repair go first.
            if wider is None or len(loop.state)-len(loop.bool_slots) >= 4:
                extra = steady.moving_forms(bank,budget) if profile in steady.PROFILES else ()
                richer = augment(bank, failures, budget, stats, extra=extra)
                if richer is not None:
                    stats["alternative_thresholds"] = stats.pop("thresholds", [])
                    stats["new_limits"] = len(richer.cuts)-len(bank.cuts)
                    wider = richer
        if wider is not None:
            bank = wider
            # Retain the selected control projection, rebuild the new numerical
            # least cover from facts. Avoid treating coarse implied states as facts.
            proof, log = retry(loop, bank, [], budget, stats)
            if proof or not log["collision"]:
                return proof and (profile+" verified all three conditions", proof[1])
    for _ in range(24):
        budget.remaining_ms()
        history = History(loop, log, bank=bank.reset())
        for points, demand in conflicts(history, budget):
            cut = choose(bank, points, demand)
            if cut is not None:
                break
        else:
            stats["halt"] = "no split"
            return None
        key = bank.key(demand)[:len(bits)]
        splits.setdefault(key, []).append(cut)
        stats["cuts"].append([key, cut.kind, cut.text()])
        stats["restarts"] += 1
        proof, log = retry(loop, bank, seeds(history), budget, stats)
        if proof:
            stats["halt"] = "proved"
            return profile+" verified all three conditions", proof[1]
        if not log["collision"]:
            return None
    stats["halt"] = "split limit"
    return None


def attempt(loop, log, wall, parent, stats, profile):
    start = monotonic()
    protected = profile in steady.PROFILES
    reserve = steady.TRACE_RESERVE if protected and steady.wide_projection(loop) else .90
    budget = Budget(4100 if protected else 3600)
    budget.deadline = min(budget.deadline, wall.deadline-reserve)
    try:
        return repair(loop, log, budget, stats, profile)
    except (SearchStopped, ValueError, RecursionError, z3.Z3Exception) as exc:
        stats["halt"] = str(exc)[:100]
        return None
    finally:
        stats["ms"] = round(1000*(monotonic()-start), 2)
        for name,count in budget.queries.items():
            parent.queries[name] += count
