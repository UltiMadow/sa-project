"""Scheduling and fallback choices for the steady context profile.

All decisions use the current input shape or live ICE observations only.
"""
from itertools import combinations, product
from math import lcm
from time import monotonic

import z3

from .contexts import MAX_BITS
from .model import ExpressionParser
from .relational import _syntax, nodes, symbols

PROFILE = "context-steady"
PACED = "context-paced"
PROBE = "context-probe"
HANDOFF = "context-handoff"
# Independent switches. All four variants inherit the same context domain,
# replay reserve, goal zones and conflict-based affine templates.
PROFILES = (PROFILE, PROBE, PACED, HANDOFF)
PACED_PREFIX = (PROBE, PACED)
EARLY_REPAIR = (HANDOFF, PACED)
TRACE_RESERVE = 1.50


def wide_graph(loop):
    # On large, wide graphs, leave time for relation-local masks after compression.
    return (not loop.bool_slots and len(loop.relation_arities) >= 16
            and max(loop.relation_arities) > 8)


def wide_projection(loop):
    return (len(loop.relation_arities) == 1 and len(loop.bool_slots) > MAX_BITS
            and len(loop.state) >= 32)


def early_limit(loop, timeout_ms, normal):
    return max(normal, min(1100, timeout_ms//8)) if wide_projection(loop) else normal


def repair_window(loop):
    """Seconds to protect, including the final check, after a real collision."""
    n = len(loop.state)-len(loop.bool_slots)
    return 4.6 if n >= 4 else 3.8


def prefer_splits(loop, stats):
    # Small rounded offsets often admit a cheap split on the current grid.
    # Keep threshold learning for separated, large constant landmarks.
    return (len(loop.state)-len(loop.bool_slots) <= 3 and not stats.get("axes")
            and bool(stats.get("thresholds")) and all(abs(k)<=8 for k in stats["thresholds"])
            and all(abs(k)<=8 for k in loop.constants))


def strides(loop, slots, budget):
    """Read literal updates x' - x = c. They need not hold on every branch."""
    variables = loop.state+loop.next_state
    parser = ExpressionParser(tuple(map(str, variables)))
    scope = set(variables)
    width = len(loop.state)
    sizes = {}
    for k,node in enumerate(nodes([loop.transition])):
        if k%64 == 0:
            budget.remaining_ms()
        if k>=4096 or len(sizes)>3:
            break
        if not z3.is_eq(node) or not z3.is_int(node.arg(0)):
            continue
        try:
            a,b = (parser.linear(_syntax(v,scope)) for v in node.children())
        except ValueError:
            continue
        diff = a.add(b.scale(-1))
        step = abs(diff.constant)
        if not 1<=step<=3:
            continue
        terms = [(i,w) for i,w in enumerate(diff.coefficients) if w]
        if len(terms)!=2:
            continue
        (i,u),(j,v) = terms
        if i in slots and j==width+i and abs(u)==1 and u==-v:
            sizes[i] = min(step, sizes.get(i,step))
    return sizes


def moving_forms(bank, budget):
    """Balance a triple of counter updates, leaving the existing basis intact."""
    slots = [i for i,j in bank.axes if j is None]
    if not 4<=len(slots)<=6:
        return []
    steps = strides(bank.loop, slots, budget)
    if len(steps)!=3:
        return []
    active = sorted(steps)
    unit = lcm(*steps.values())
    weights = [unit//steps[i] for i in active]
    if max(weights)>3:
        return []
    forms = []
    for a in dict.fromkeys([(1,1,1),tuple(weights)]):
        for b,c in product((-1,1),repeat=2):
            forms.append(tuple(zip(active,(a[0],b*a[1],c*a[2]))))
    for i,j in combinations(range(3),2):
        if weights[i]!=weights[j]:
            forms.append(((active[i],weights[i]),(active[j],-weights[j])))
    return forms


def goal_zones(graph, budget, stats):
    """Cheap per-location Houdini pass over variables in reduced error guards."""
    from .locations import violation
    from .edge_queries import EdgeQueries

    relevant = set()
    for (_,dest), body in graph.edges.items():
        if dest is None:
            relevant.update(symbols(body))
    slots = [i for i,x in enumerate(graph.x) if x in relevant]
    if not 1<=len(slots)<=8:
        return None
    teacher = EdgeQueries(graph,{})
    levels = {}
    inv = {i:z3.BoolVal(False) for i in graph.live}
    for k in range(96):
        budget.remaining_ms()
        stats["goal_rounds"] = k+1
        sample = violation(graph, inv, budget, teacher=teacher)
        if sample is None:
            return inv
        _, target = sample
        if target is None:
            return None
        j,p = target
        # Targets are samples of the current abstract edge. Relax their
        # bounds monotonically. No sampled transition is reported as an error.
        # Every live location has its own arity. Seed only the destination.
        visible = [i for i in slots if i<graph.live[j]]+[None]
        bounds = levels.setdefault(j,{})
        terms = []
        for a,b in combinations(visible,2):
            value = p[a]-(p[b] if b is not None else 0)
            expr = graph.x[a]-graph.x[b] if b is not None else graph.x[a]
            for sign in (-1,1):
                key = (a,b,sign)
                level = max(bounds.get(key,-2),sign*value)
                bounds[key] = level
                if level<=2:
                    terms.append((expr if sign==1 else -expr)<=level)
        inv[j] = z3.And(*terms) if terms else z3.BoolVal(True)
    return None

def prefix(search, bound, budget, start, stats):
    """Keep a slow wide prefix resumable. Only pay extra after depth eight."""
    ceiling = budget.deadline
    budget.deadline = min(ceiling, start+.50)
    split = min(8,bound)
    stats["prefix_slice_ms"] = round((budget.deadline-start)*1000,3)
    result = search.search(split,budget)
    if result is not None or split==bound:
        return result
    budget.remaining_ms()
    elapsed = monotonic()-start
    # Predict time for the other eight frames, plus some allowance for
    # increasing costs. Never increase the caller's hard cap.
    target = max(.50, 2.5*elapsed+.12)
    budget.deadline = min(ceiling,start+target)
    stats["prefix_checkpoint_ms"] = round(elapsed*1000,3)
    stats["prefix_slice_ms"] = round((budget.deadline-start)*1000,3)
    return search.search(bound,budget)


def yield_to_repair(rounds, expanded, seconds):
    """Only after a logged collision and a sustained, unsuccessful pair search."""
    return expanded >= 48 and (seconds >= .40 or rounds >= 128)
