"""Synthesize compressed error witnesses by solving for repeated guarded branch words."""

from __future__ import annotations

import sys
from dataclasses import dataclass
from itertools import product
from time import monotonic

import z3

from .depth import progress_forms
from .graph import CounterexampleGraph
from .guided import MAX_ENDPOINTS, guided_bmc
from .history import Snapshot
from .ice import Budget, SearchStopped, dot
from .relations import plan
from .trace import (ACCEL_MODES, SEGMENT_SCHEMA, InvalidSegment, _holds, check_trace,
                    program_digest)

MAX_PHASES = 6
MAX_WORDS = 16
MAX_REFINEMENTS = 12
ACCEL_MS = 1000
ACCEL_FRACTION = 0.25


def _has_mod(expr):
    return z3.is_mod(expr) or any(_has_mod(arg) for arg in expr.children())


@dataclass(frozen=True)
class _Quadratic:
    diff: tuple
    shift: tuple
    drift: tuple

    def delta(self, start):
        return tuple(dot(row, start)+d for row, d in zip(self.diff, self.shift))


def _repeated_update(branch):
    """For x'=Ax+b derive either a translation or constant second differences."""
    a = tuple(v.coefficients for v in branch)
    b = tuple(v.constant for v in branch)
    diff = tuple(tuple(v-int(i == j) for j, v in enumerate(row)) for i, row in enumerate(a))
    if not any(map(any, diff)):
        return b
    if not any(dot(row, col) for row in diff for col in zip(*diff)):
        # (A-I)^2 = 0, so the displacement on step i is (A-I)x0 + b + i(A-I)b.
        return _Quadratic(diff, b, tuple(dot(row, b) for row in diff))
    if not any(dot(row, col) for row in diff for col in zip(*a)):
        # After one arbitrary step an idempotent A has constant displacement Ab.
        return tuple(dot(row, b) for row in a)
    return None


def _words(loop, single):
    """One branch per word, plus short periodic alternatives for modular guards.

    A reset can repeat with zero displacement on its reset coordinate. The
    original branch equations must also hold. A general update can run once.
    """
    updates = loop.syntax.updates if loop.syntax else ()
    words, translations = [], []
    for number, branch in enumerate(updates, 1):
        delta = _repeated_update(branch)
        if delta is not None:
            words.append(((number, delta),))
        if isinstance(delta, tuple) and all(
                v.coefficients == tuple(int(i == j) for j in range(len(branch)))
                for i, v in enumerate(branch)):
            translations.append((number, delta))
        else:
            words.append(((number, None),))
    if not single and len(translations) >= 2 and (_has_mod(loop.guard) or _has_mod(loop.transition)):
        for length in (2, 3):
            for word in product(translations, repeat=length):
                if len(words) >= MAX_WORDS:
                    return words
                if len(set(word)) > 1:
                    words.append(word)
    return words


def _shift(point, delta, scale=1):
    return tuple(x+scale*d for x, d in zip(point, delta, strict=True))


def _step(loop, branch, before, after):
    return z3.substitute(z3.And(loop.guard, loop.transition.arg(branch-1)),
                         *zip(loop.state + loop.next_state, before + after, strict=True))


def _body(loop, word, before, iteration):
    number, rule = word[0]
    if isinstance(rule, _Quadratic):
        delta = rule.delta(before)
        point = _quadratic_point(before, delta, rule.drift, iteration)
        after = _quadratic_point(before, delta, rule.drift, iteration+1)
        return _step(loop, number, point, after), delta
    stride = tuple(map(sum, zip(*(d for _, d in word))))
    point = _shift(before, stride, iteration)
    checks = []
    for branch, delta in word:
        after = _shift(point, delta)
        checks.append(_step(loop, branch, point, after))
        point = after
    return z3.And(*checks), stride


def _quadratic_point(start, delta, drift, i):
    triangle = i*(i-1)//2 if type(i) is int else i*(i-1)/2
    return tuple(v+i*d+triangle*q for v, d, q in zip(start, delta, drift))


def _phase(loop, words, solver, before):
    """First and last repetitions are necessary; the checker validates the interior."""
    after = tuple(z3.FreshInt("boundary", ctx=solver.ctx) for _ in loop.names)
    which, count, length = (z3.FreshInt(name, ctx=solver.ctx) for name in ("word", "count", "length"))
    options = []
    for idx, word in enumerate(words):
        if word[0][1] is None:
            action = z3.And(count == 1, _step(loop, word[0][0], before, after))
        else:
            first, stride = _body(loop, word, before, 0)
            last, _ = _body(loop, word, before, count-1)
            rule = word[0][1]
            target = (_quadratic_point(before, stride, rule.drift, count)
                      if isinstance(rule, _Quadratic) else _shift(before, stride, count))
            action = z3.And(first, last, *(x == y for x, y in zip(after, target)))
        options.append(z3.And(which == idx, length == len(word)*count, action))
    solver.add(count > 0, z3.simplify(z3.Or(*options)))
    return before, after, which, count, length


def _concrete(model, terms):
    return tuple(model.eval(x, model_completion=True).as_long() for x in terms)


def _edges(loop, path):
    """Turn a short ICE fragment into explicit legal steps, including arbitrary resets."""
    steps = []
    for x, y in zip(path, path[1:]):
        for idx, branch in enumerate(loop.transition.children(), 1):
            if _holds(branch, loop.state + loop.next_state, x + y):
                steps.append([idx, [b-a for a, b in zip(x, y)]])
                break
        else:
            raise ValueError("invalid ICE edge")
    return [dict(repeat=1, steps=steps)] if steps else []


def _candidate(loop, mode, graph, anchored, phases, words, model):
    s = _concrete(model, phases[0][0])
    t = _concrete(model, phases[-1][1])
    prefix = graph.prefix(s) if anchored else [s]
    suffix = graph.suffix(t) if anchored else [t]
    segments = _edges(loop, prefix)
    offset = len(segments)
    for before, after, choice, count, _ in phases:
        idx, n = _concrete(model, [choice, count])
        word = words[idx]
        rule = word[0][1]
        if isinstance(rule, _Quadratic):
            steps = [[word[0][0], list(rule.delta(_concrete(model, before)))]]
            segments.append(dict(repeat=n, steps=steps, drift=list(rule.drift)))
            continue
        if word[0][1] is None:
            x, y = _concrete(model, before), _concrete(model, after)
            steps = [[word[0][0], [b-a for a, b in zip(x, y)]]]
        else:
            steps = [[number, list(delta)] for number, delta in word]
        segments.append(dict(repeat=n, steps=steps))
    segments.extend(_edges(loop, suffix))
    length = sum(v["repeat"]*len(v["steps"]) for v in segments)
    trace = dict(schema=SEGMENT_SCHEMA, source=mode, variables=list(loop.names),
                 program_sha256=program_digest(loop), initial=list(prefix[0]), depth=length, segments=segments)
    return trace, offset, len(prefix)-1, len(suffix)-1


def _summary(loop, graph, mode, bound, budget, deadline, stats):
    single = mode == "accelerate-single"
    words = _words(loop, single)
    stats["words"] = len(words)
    budget.remaining_ms(deadline)
    starts, ends = graph.endpoints(loop, "relation", MAX_ENDPOINTS, bound)
    pairs = plan(loop, graph, progress_forms(loop), starts, ends, bound,
                 MAX_ENDPOINTS, retreat=True)["pairs"]
    stats["anchors"] = len(pairs)
    # Prefer ICE connections, then permit arbitrary initial/error states.
    initial = loop.state
    bad = z3.And(loop.exit_condition, z3.Not(loop.postcondition))
    solver = z3.Solver(ctx=loop.guard.ctx)
    solver.add(loop.precondition, bad)
    if budget.check(solver, "verification", deadline=deadline) == z3.sat:
        trace = dict(schema=SEGMENT_SCHEMA, source=mode, variables=list(loop.names),
                     program_sha256=program_digest(loop), initial=list(_concrete(solver.model(), initial)),
                     depth=0, segments=[])
        check_trace(loop, trace, budget, deadline=deadline)
        return trace
    if not words:
        stats["stop"] = "no affine branch templates"
        return None
    solver = z3.Solver(ctx=loop.guard.ctx)
    point = initial
    phases = []
    total = 0
    for _ in range(min(1 if single else MAX_PHASES, bound)):
        budget.remaining_ms(deadline)
        stage = _phase(loop, words, solver, point)
        phases.append(stage)
        point = stage[1]
        total += stage[-1]
        solver.add(total <= bound)
        for anchored in ([True, False] if pairs else [False]):
            solver.push()
            try:
                if anchored:
                    solver.add(z3.Or(*(z3.And(total == p["gap"], *(
                        x == v for x, v in zip(initial + point, p["start"] + p["end"])))
                        for p in pairs)))
                else:
                    solver.add(loop.precondition, z3.substitute(bad, *zip(loop.state, point)))
                while budget.check(solver, "verification", deadline=deadline) == z3.sat:
                    model = solver.model()
                    trace, offset, a, b = _candidate(loop, mode, graph, anchored, phases, words, model)
                    if trace["depth"] > bound:
                        raise ValueError("accelerated trace exceeds bound")
                    started = monotonic()
                    queries = budget.queries["verification"]
                    try:
                        check_trace(loop, trace, budget, deadline=deadline)
                    except InvalidSegment as exc:
                        index = exc.segment - offset
                        if not 0 <= index < len(phases):
                            raise ValueError("invalid ICE path fragment") from exc
                        if stats["refinements"] >= MAX_REFINEMENTS:
                            stats["stop"] = "refinement limit"
                            return None
                        x, _, choice, count, _ = phases[index]
                        idx = model.eval(choice).as_long()
                        if words[idx][0][1] is None:
                            return None
                        stats["refinements"] += 1
                        # The offending interior iteration must also obey the full step.
                        required, _ = _body(loop, words[idx], x, exc.iteration)
                        solver.add(z3.Implies(z3.And(choice == idx, count > exc.iteration), required))
                        continue
                    finally:
                        stats["checks"] += budget.queries["verification"] - queries
                        stats["replay_ms"] += (monotonic()-started)*1000
                    stats.update(anchored=anchored, phases=len(phases), prefix=a, suffix=b)
                    return trace
            finally:
                solver.pop()
    return None


def accelerated_bmc(loop, history, strategy="accelerate", *, timeout_ms=10000, max_depth=None,
                    fallback=True, budget=None, prefix_search=None):
    """Use a small slice for summaries; preserve the relation/BMC fallback's total deadline."""
    if (strategy not in ACCEL_MODES or timeout_ms <= 0 or
            (max_depth is not None and (type(max_depth) is not int or max_depth < 0))):
        raise ValueError("invalid acceleration options")
    budget = budget or Budget(timeout_ms)
    started = monotonic()
    bound = sys.maxsize-1 if max_depth is None else max_depth
    deadline = (min(started+ACCEL_MS/1000, started+(budget.deadline-started)*ACCEL_FRACTION)
                if fallback else budget.deadline)
    if isinstance(history, Snapshot):
        if history.program_sha256 != program_digest(loop) or history.variables != loop.names:
            raise ValueError("snapshot belongs to a different program")
        history = history.examples
    graph = CounterexampleGraph(history)
    stats = dict(anchors=0, words=0, phases=0, anchored=False, checks=0, refinements=0,
                 prefix=0, suffix=0, replay_ms=0.0, stop="no summary")
    path = graph.complete()
    direct = path is not None and len(path)-1 <= bound
    before = budget.queries["verification"]
    trace = None
    if not direct:
        try:
            trace = _summary(loop, graph, strategy, bound, budget, deadline, stats)
        except (SearchStopped, ValueError) as stop:
            stats["stop"] = str(stop)
    else:
        stats["stop"] = "already connected"
    stats["queries"] = budget.queries["verification"] - before
    stats["elapsed_ms"] = round((monotonic()-started)*1000, 3)
    stats["replay_ms"] = round(stats["replay_ms"], 3)
    if trace is None and (fallback or direct):
        r = guided_bmc(loop, history, "relation", budget=budget, max_depth=max_depth, fallback=fallback,
                       prefix_search=prefix_search)
        r.update(strategy=strategy, acceleration=stats, queries=r["queries"]+stats["queries"],
                 elapsed_ms=round((monotonic()-started)*1000, 3),
                 replay_ms=round(stats["replay_ms"]+r["replay_ms"], 3))
        return r
    depth = trace["depth"] if trace else None
    if trace:
        stats["stop"] = "verified"
    return dict(strategy=strategy, status="VIOLATED" if trace else "UNKNOWN",
                reason="verified segmented trace" if trace else stats["stop"], trace=trace, depth=depth,
                via="accelerated" if trace else "none", prefix=stats["prefix"], suffix=stats["suffix"],
                gap=depth-stats["prefix"]-stats["suffix"] if trace else None, graph=graph.statistics(),
                starts=0, ends=0, guided_queries=0, guided_unsat=0, plain_queries=0,
                guide_stop="", guided_ms=0.0, last_unsat=-1, acceleration=stats, queries=stats["queries"],
                elapsed_ms=stats["elapsed_ms"], replay_ms=stats["replay_ms"])
