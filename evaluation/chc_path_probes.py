"""Counterfactual checks at the first incompatible source of a historical path."""

import z3

from loopinv.bmc import Unrolling
from loopinv.ice import Budget, SearchStopped


def pair(bank, points, demand):
    """Look for two existing zone atoms whose disjunction keeps the samples and rejects the demand.

    For each axis use the largest available cut strictly below the demand.
    Tighter cuts cannot cover more support. Retain one atom per support mask.
    """
    target = bank.vector(demand)
    vectors = [bank.vector(p) for p in sorted(points)]
    masks = {}
    for k, level in enumerate(target):
        if not level:
            continue
        covered = sum(1 << n for n,v in enumerate(vectors) if v[k] < level)
        if covered:
            masks.setdefault(covered, k)
    full = (1 << len(vectors))-1
    if full in masks:
        raise ValueError("demand outside joined zone")

    def atom(k):
        i,j = bank.axes[k//2]
        term = f"x{i}" if j is None else f"(x{i}-x{j})"
        return ("-" if k%2 else "") + term + "<=" + str(bank.cuts[target[k]-1])

    for a,i in masks.items():
        for b,j in masks.items():
            if a|b == full:
                return f"{atom(i)} or {atom(j)}", (i,j)
    return "", ()


def geometry(history, link, budget):
    """Hold the Boolean key fixed. Test joins, linear separability, and splits."""
    bank, demand = history.bank, link.demand
    points = sorted(history.supports(link))
    target = bank.vector(demand)
    single = any(all(x<=y for x,y in zip(target,bank.vector(p),strict=True)) for p in points)
    # Rational convex combinations. SAT rules out *any* linear inequality
    # keeping all these finite support points and excluding this source.
    solver = z3.Solver()
    weights = [z3.FreshReal("weight") for _ in points]
    solver.add(z3.Sum(weights)==1, *(w>=0 for w in weights))
    for i,value in enumerate(demand):
        solver.add(z3.Sum([w*p[i] for w,p in zip(weights,points)])==value)
    inside = budget.check(solver, "verification") == z3.sat
    used = history.supports(link, at_use=True)
    final = {e.point for e in history.by_key[link.version.key]}
    return dict(single=single, hull=inside, pair=pair(bank,points,demand)[0],
                pair_use=pair(bank,used,demand)[0], pair_end=pair(bank,final,demand)[0])


def unrestricted(search, demand, depth, budget):
    """Return one reachable depth, preferring the exact one. No region constraints."""
    loop = search.loop
    target = z3.And(*(x==v for x,v in zip(loop.state,demand,strict=True)))
    while len(search.states) <= depth:
        budget.remaining_ms()
        search.extend()
    if search.probe(budget, target=target) is not None:
        return [depth]
    # A shorter run may deadlock. Never ask it to satisfy a longer suffix.
    shorter = Unrolling(loop)
    for i in range(depth):
        if i:
            shorter.extend()
        if shorter.probe(budget, target=target) is not None:
            return [i]
    return []


def challenge(history, link, depth):
    """Can the first fitted pair at use exclude a real execution in this key?"""
    budget = Budget(10_000)
    bank, loop = history.bank, history.loop
    points = history.supports(link, at_use=True)
    _, indices = pair(bank,points,link.demand)
    if not indices:
        return dict(result="absent")
    limits = bank.vector(link.demand)
    violation = z3.And(*(loop.state[i]==v for i,v in zip(bank.bits,link.version.key)),
                       *(bank.exprs[0][i] > bank.cuts[limits[i]-1] for i in indices))
    search = Unrolling(loop)
    try:
        for i in range(depth+1):
            if i:
                search.extend()
            witness = search.probe(budget,target=violation)
            budget.remaining_ms()
            if witness is not None:
                return dict(result="rejected", depth=i, states=witness)
        return dict(result="bounded")
    except SearchStopped:
        return dict(result="unknown")


def counterfactual(history, loss):
    budget = Budget(10_000)
    path = history.path()
    result = geometry(history, path[loss], budget)
    # All earlier demands have actual executions along the restricted prefix.
    # If a different prefix reaches this demand, keep tracing until no path
    # reaches the next one within its depth. Never extrapolate past that bound.
    result.update(reachable=None, alternative=[], frontier=None)
    search = Unrolling(history.loop)
    try:
        for i in range(loss, len(path)):
            depths = unrestricted(search, path[i].demand, i, budget)
            budget.remaining_ms()
            if i == loss:
                result["reachable"] = depths
            if depths:
                result["alternative"].append(depths)
                continue
            info = geometry(history, path[i], budget) if i != loss else {
                k:result[k] for k in ("single","hull","pair","pair_use","pair_end")}
            budget.remaining_ms()
            result["frontier"] = dict(depth=i, challenge=challenge(history,path[i],i), **info)
            break
    except SearchStopped:
        result["timeout"] = True
    return result
