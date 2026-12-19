"""Connect known prefixes and suffixes using incremental exact-length SMT queries."""

from __future__ import annotations

import sys
from time import monotonic

import z3

from .bmc import Unrolling
from .depth import RELATION_MODES, SCHEDULED_MODES, fixed_coordinates, predict_gaps, progress_forms
from .graph import CounterexampleGraph
from .history import Snapshot
from .ice import Budget, SearchStopped
from .relations import pair_coordinates, plan
from .trace import GUIDED, certify, program_digest

STRATEGIES = ("plain", *GUIDED)
MAX_ENDPOINTS = 8
GUIDE_FRACTION = 1 / 3


def _membership(variables, points, distances, cost):
    """A disjunction of whole tuples, never a product of independent projections."""
    terms = []
    for point in points:
        match = [x == v for x, v in zip(variables, point, strict=True)]
        if cost is not None:
            match.append(cost == distances[point])
        terms.append(z3.And(*match))
    return z3.Or(*terms)


def _paired_goals(loop, pairs):
    # A common selector prevents cross-pairing starts and ends at the same depth.
    selector = z3.FreshInt("pair", ctx=loop.guard.ctx) if len(pairs) > 1 else None

    def match(field):
        terms = []
        for i, pair in enumerate(pairs):
            eqs = [x == v for x, v in zip(loop.state, pair[field], strict=True)]
            if selector is not None:
                eqs.append(selector == i)
            terms.append(z3.And(*eqs))
        return z3.Or(*terms)

    return match("start"), match("end")


def _connect(loop, graph, strategy, budget, deadline, max_depth, limit, stats):
    bound = sys.maxsize - 1 if max_depth is None else max_depth
    starts, ends = graph.endpoints(loop, strategy, limit, bound)
    stats.update(starts=len(starts), ends=len(ends))
    if (strategy != "suffix" and not starts) or (strategy != "prefix" and not ends):
        stats["guide_stop"] = "no compatible endpoints"
        return None
    paired = strategy in RELATION_MODES
    if strategy in SCHEDULED_MODES:
        forms = progress_forms(loop)
        if paired:
            schedule = plan(loop, graph, forms, starts, ends, bound, limit, retreat=strategy == "relation")
            stats["relations"] = schedule
            gaps = sorted({p["gap"] for p in schedule["pairs"]})
        else:
            gaps = predict_gaps(forms, graph, starts, ends, bound)
        stats.update(progress=forms, predicted_gaps=gaps)
        if not gaps:
            stats["guide_stop"] = "no feasible gap" if forms else "no common affine progress"
            if paired and schedule["rejected"]:
                stats["guide_stop"] = "all pairs excluded"
            return None
    else:
        shortest = min((graph.forward[p] for p in starts), default=0) + min(
            (graph.backward[p] for p in ends), default=0)
        gaps = range(bound - shortest + 1)
    if not paired:
        # Paired schedules already charge both concrete distances to the depth bound.
        a = z3.FreshInt("prefix_len", ctx=loop.guard.ctx) if starts and max_depth is not None else None
        b = z3.FreshInt("suffix_len", ctx=loop.guard.ctx) if ends and max_depth is not None else None
        start = _membership(loop.state, starts, graph.forward, a) if starts else loop.precondition
        fixed = fixed_coordinates(loop, starts) if strategy == "depth" else {}
        search = Unrolling(loop, start=start)
        target = _membership(loop.state, ends, graph.backward, b) if ends else search.bad
        longest = max((graph.forward[p] for p in starts), default=0) + max(
            (graph.backward[p] for p in ends), default=0)
    for gap in gaps:
        budget.remaining_ms(deadline)
        if strategy in SCHEDULED_MODES:
            # Each candidate is a one-shot check. Never keep a previous goal.
            if paired:
                pairs = [p for p in schedule["pairs"] if p["gap"] == gap]
                start, target = _paired_goals(loop, pairs)
                fixed = pair_coordinates(loop, pairs, tighten=strategy == "relation")
            if paired or gap != gaps[0]:
                search = Unrolling(loop, start=start)
            for frame in range(1, gap + 1):
                budget.remaining_ms(deadline)
                state = tuple(z3.IntVal(fixed[i][0] + frame*fixed[i][1], ctx=loop.guard.ctx) if i in fixed
                              else z3.FreshInt("trace", ctx=loop.guard.ctx) for i in range(len(loop.names)))
                search.extend(state)
        elif gap:
            search.extend()
        goal = target
        if not paired and gap + longest > bound:
            costs = [v for v in (a, b) if v is not None]
            goal = z3.And(goal, z3.Sum(*costs) <= bound - gap)
        middle = search.probe(budget, target=goal, deadline=deadline,
                              final=strategy in SCHEDULED_MODES)
        if middle is None:
            stats["guided_unsat"] += 1
            continue
        prefix = graph.prefix(middle[0]) if starts else [middle[0]]
        suffix = graph.suffix(middle[-1]) if ends else [middle[-1]]
        stats.update(prefix=len(prefix)-1, suffix=len(suffix)-1, gap=gap, guide_stop="sat")
        return prefix[:-1] + middle + suffix[1:]
    stats["guide_stop"] = "predicted gaps exhausted" if strategy in SCHEDULED_MODES else "gap bound exhausted"
    return None


def guided_bmc(loop, history, strategy="bidirectional", *, max_depth=None, timeout_ms=10000,
               fallback=True, max_endpoints=MAX_ENDPOINTS, budget=None, prefix_search=None):
    """Search a frozen history. A successful join proves reachability, not minimality.

    'plain' is the same-budget no-guidance control. All strategies first recover
    already complete paths, then (optionally) fall back to unrestricted BMC, optionally resuming the scheduler’s exact prefix.
    """
    if strategy not in STRATEGIES or max_endpoints < 1 or timeout_ms <= 0:
        raise ValueError("invalid strategy, endpoint limit or timeout")
    if max_depth is not None and (type(max_depth) is not int or max_depth < 0):
        raise ValueError("max_depth must be a nonnegative full trace bound")
    budget = budget or Budget(timeout_ms)
    started = monotonic()
    stats = dict(strategy=strategy, via="none", prefix=0, gap=None, suffix=0, starts=0, ends=0,
                 guided_queries=0, guided_unsat=0, guided_ms=0.0, guide_stop="", plain_queries=0,
                 last_unsat=-1, replay_ms=0.0, graph={})
    if strategy in SCHEDULED_MODES:
        stats.update(progress=(), predicted_gaps=[])
    if strategy in RELATION_MODES:
        stats["relations"] = dict(pairs=[], rejected=[])

    def result(reason, trace=None):
        return dict(status="VIOLATED" if trace is not None else "UNKNOWN", reason=reason,
                    trace=trace, depth=trace["depth"] if trace else None,
                    queries=stats["guided_queries"] + stats["plain_queries"],
                    elapsed_ms=round((monotonic()-started)*1000, 3), **stats)

    def replay(points, source, via):
        if max_depth is not None and len(points)-1 > max_depth:
            raise ValueError("full path exceeds depth bound")
        before = monotonic()
        try:
            trace = certify(loop, points, source, budget)
        finally:
            stats["replay_ms"] = round((monotonic()-before)*1000, 3)
        stats["via"] = via
        return result("verified error trace", trace)

    try:
        budget.remaining_ms()
        if isinstance(history, Snapshot):
            if history.program_sha256 != program_digest(loop) or history.variables != loop.names:
                raise ValueError("snapshot belongs to a different program")
            history = history.examples
        graph = CounterexampleGraph(history)
        stats["graph"] = graph.statistics()
        path = graph.complete()
        if path is not None and (max_depth is None or len(path)-1 <= max_depth):
            return replay(path, "ice-graph", "graph")
        if strategy != "plain":
            before = monotonic()
            deadline = (before + (budget.deadline-before)*GUIDE_FRACTION if fallback else budget.deadline)
            initial = budget.queries["verification"]
            try:
                path = _connect(loop, graph, strategy, budget, deadline, max_depth, max_endpoints, stats)
            except SearchStopped as stop:
                path = None
                stats["guide_stop"] = str(stop)
            finally:
                stats["guided_ms"] = round((monotonic()-before)*1000, 3)
                stats["guided_queries"] = budget.queries["verification"] - initial
            if path is not None:
                return replay(path, strategy, "guided")
            if not fallback:
                return result(stats["guide_stop"])
        # Restricted UNSAT or unknown cannot justify skipping any ordinary depth.
        budget.remaining_ms()
        plain = prefix_search if prefix_search is not None else Unrolling(loop)
        if prefix_search is not None:
            if program_digest(plain.loop) != program_digest(loop) or plain.loop.names != loop.names:
                raise ValueError("prefix belongs to a different program")
            stats["resumed_unsat"] = plain.last_unsat
        initial = budget.queries["verification"]
        try:
            path = plain.search(sys.maxsize-1 if max_depth is None else max_depth, budget)
        finally:
            stats["plain_queries"] = budget.queries["verification"] - initial
            stats["last_unsat"] = plain.last_unsat
        if path is not None:
            stats.update(prefix=0, gap=len(path)-1, suffix=0)
            return replay(path, "bmc", "plain" if strategy == "plain" else "fallback")
        budget.remaining_ms()
        return result("depth bound exhausted")
    except (ValueError, SearchStopped) as exc:
        return result(str(exc))
