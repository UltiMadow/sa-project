"""Finite ICE refinement over a Boolean guard and pairs of integer cuts."""

from __future__ import annotations

import ast
from bisect import bisect_left
from collections import Counter
from itertools import combinations
from time import monotonic

import z3

from .congruence import InvariantParser
from .ice import Budget, SearchStopped
from .locations import rename, sat_model
from .relational import _syntax, conjuncts, symbols

REASON = "guarded bounds verified all three conditions"
CUTS = (-1, 0, 1)
WIDTH = 8


def directions(loop, history, ranked):
    """Count cross-step uses. History affects priority, never validity."""
    src = {v.get_id(): i for i, v in enumerate(loop.state)}
    dst = {v.get_id() for v in loop.next_state}
    uses = Counter()
    t = loop.transition
    while z3.is_or(t) and t.num_args() == 1:
        t = t.arg(0)
    for c in conjuncts(t):
        support = {v.get_id() for v in symbols(c)}
        if support & dst:
            uses.update(src[i] for i in support if i in src)
    bits = sorted(i for i in uses if i in loop.bool_slots)
    ints = sorted(i for i in uses if i not in loop.bool_slots)
    if not ranked:
        return bits[:1], ints[:WIDTH], [i for i in ints[:WIDTH] if uses[i] == 1]

    # Prioritize observed changes and cuts separating entry from exit examples.
    edges = [(e.state, e.next_state) for e in history if e.next_state is not None]
    pos = [e.state for e in history if e.phase == "initialization"]
    neg = [e.state for e in history if e.phase == "exit"]

    def score(i):
        changes = sum(x[i] != y[i] for x, y in edges)
        separation = sum(abs(len(neg)*sum(x[i] <= c for x in pos)
                             - len(pos)*sum(x[i] <= c for x in neg)) for c in CUTS)
        return uses[i] > 1, changes, separation, uses[i]

    scores = {i: score(i) for i in bits+ints}
    bits.sort(key=scores.get, reverse=True)
    ints.sort(key=scores.get, reverse=True)
    # Single-use copies often carry equalities. Give them a separate small
    # pool, preferring slots that did not move on the observed edges.
    copies = [i for i in ints if uses[i] == 1]
    return bits[:1], ints[:WIDTH], sorted(copies, key=scores.get)[:WIDTH]


def strongest(points, n, levels):
    """Compute the strongest conjunction of single cuts and binary ORs.

    Entry p[i] is the first threshold admitting point p on axis i, or
    'levels' if none. For each left cut, only points it rejects constrain
    the right cut. Emit a pair only when the right cut gets strictly tighter.
    """
    if not points:
        return {()}
    maxima = [max(p[i] for p in points) for i in range(n)]
    clauses = {(i*levels+c,) for i, c in enumerate(maxima) if c < levels}
    for i in range(n):
        previous = maxima
        for c in range(maxima[i]):
            subset = [p for p in points if p[i] > c]
            if len(subset) == len(points):
                continue
            conditional = [max(p[j] for p in subset) for j in range(n)]
            for j in range(i+1, n):
                if conditional[j] < previous[j]:
                    clauses.add((i*levels+c, j*levels+conditional[j]))
            previous = conditional
    return clauses


def property_hint(loop):
    # Drop syntactic Bool domain guards only in the candidate. All three
    # checks below, including safety, still use the unmodified relations.
    domain = {bound for i in loop.bool_slots for bound in (loop.state[i] >= 0, loop.state[i] <= 1)}
    bad = z3.simplify(z3.And(loop.exit_condition, z3.Not(loop.postcondition)))
    return z3.simplify(z3.Not(z3.And(*(c for c in conjuncts(bad) if c not in domain))))


def certificate(loop, invariant, budget, *, memoize=False):
    text = ast.unparse(_syntax(z3.simplify(invariant), set(loop.state), memoize=memoize))
    if len(text) > 32000:
        raise SearchStopped("large guarded certificate")
    parser = InvariantParser(loop.names)
    inv = parser.boolean(parser.parse(text, "invariant"), loop.state)
    later = rename(inv, loop.state, loop.next_state)
    for violation in (z3.And(loop.precondition, z3.Not(inv)),
                      z3.And(inv, loop.guard, loop.transition, z3.Not(later)),
                      z3.And(inv, loop.exit_condition, z3.Not(loop.postcondition))):
        if sat_model(violation, budget) is not None:
            raise SearchStopped("guarded candidate rejected")
    return REASON, text


def witness(solver, budget, *constraints):
    solver.push()
    try:
        solver.add(*constraints)
        if budget.check(solver, "verification") == z3.sat:
            return solver.model()
    finally:
        solver.pop()


def refine(loop, gate, slots, copies, budget, stats):
    init, step = z3.Solver(), z3.Solver()
    init.add(loop.precondition)
    step.add(loop.guard, loop.transition)
    q = property_hint(loop)
    later = rename(q, loop.state, loop.next_state)
    axes = [(i, s) for i in slots for s in (1, -1)]
    equalities = list(combinations(copies, 2))
    points = set()
    levels = len(CUTS)

    def atoms(state):
        # x <= c and 1-x <= c are complementary directions at cut 0.
        return [s*state[i]+int(s < 0) <= c for i, s in axes for c in CUTS]

    before, after = atoms(loop.state), atoms(loop.next_state)

    def invariant(state, prop, predicates, clauses):
        terms = [prop] + [state[i] == state[j] for i, j in equalities]
        for clause in sorted(clauses):
            if len(clause) == 2:
                a, b = clause
                # Two opposite cuts of one variable can cover all integers.
                if a//(2*levels) == b//(2*levels) and CUTS[a % levels]+CUTS[b % levels] >= 0:
                    continue
            arms = [predicates[j] for j in clause]
            if gate is not None:
                arms.insert(0, state[gate] != 1)
            terms.append(z3.Or(*arms) if arms else z3.BoolVal(False))
        return z3.And(*terms)

    for _ in range(128):
        budget.remaining_ms()
        stats["rounds"] += 1
        clauses = strongest(points, len(axes), levels)
        current = invariant(loop.state, q, before, clauses)
        m = witness(init, budget, z3.Not(current))
        state, prop = loop.state, q
        if m is None:
            m = witness(step, budget, current, z3.Not(invariant(loop.next_state, later, after, clauses)))
            if m is None:
                stats.update(guard=gate, equalities=len(equalities), points=len(points))
                return certificate(loop, current, budget)
            state, prop = loop.next_state, later
        if z3.is_false(m.eval(prop, model_completion=True)):
            return None
        # We only weaken within a trial. A source admitted now stays admitted,
        # so its successor must be retained too. Restart from scratch on a
        # different guard, where this implication need no longer hold.
        equalities = [(i, j) for i, j in equalities
                      if z3.is_true(m.eval(state[i] == state[j], model_completion=True))]
        if gate is None or m.eval(state[gate], model_completion=True).as_long() == 1:
            values = {i: m.eval(state[i], model_completion=True).as_long() for i in slots}
            points.add(tuple(bisect_left(CUTS, s*values[i]+int(s < 0)) for i, s in axes))
    return None


def attempt(loop, history, ranked, parent, stats):
    """Share the original pair-search slice and leave time for its fallback."""
    budget = Budget(1800)
    budget.deadline = min(budget.deadline, budget.started + .45*(parent.deadline-budget.started))
    try:
        bits, slots, copies = directions(loop, history, ranked)
        stats.update(slots=slots, copies=copies, trials=0, rounds=0)
        if not slots:
            return None
        for gate in [*bits, None]:
            stats["trials"] += 1
            result = refine(loop, gate, slots, copies, budget, stats)
            if result is not None:
                return result
    except (SearchStopped, ValueError, z3.Z3Exception, RecursionError) as exc:
        stats["stop"] = str(exc)[:120]
    finally:
        stats["elapsed_ms"] = round((monotonic()-budget.started)*1000, 3)
        for phase, count in budget.queries.items():
            parent.queries[phase] += count
    return None
