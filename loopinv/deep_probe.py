"""Restricted long-path queries. A failed guess never changes the ordinary BMC frontier."""

from collections import Counter
from time import monotonic

import z3

from .ice import SearchStopped
from .relational import conjuncts
from .trace import certify


def controls(loop):
    """Heuristic inputs: bits not on a bare side of a next-state definition."""
    free = set(loop.bool_slots)
    by_id = {loop.next_state[i].get_id(): i for i in free}
    for eq in conjuncts(z3.simplify(loop.transition)):
        if z3.is_eq(eq):
            for side in eq.children():
                if z3.is_eq(side):
                    for x in side.children():
                        free.discard(by_id.get(x.get_id()))
    return sorted(free)


def plans(loop, bound):
    """Guess depths from literal scales, subject to a frame allocation cap."""
    if not loop.relation_edges:
        return
    large = max(loop.constants, default=0)
    limit = min(1024, 20_000 // max(1,len(loop.state)))
    if bound is not None:
        limit = min(limit,bound)
    if len(loop.relation_arities)>1:
        edges = Counter((i,j) for i,j,_ in loop.relation_edges)
        # A fact and an exit share a relation with a choice of recursive rules.
        sites = [i for i in range(len(loop.relation_arities))
                 if edges[None,i] and edges[i,None] and edges[i,i]>=2]
        if large >= 16:
            for depth in (large+large//4,large+large//2):
                if depth<=limit:
                    for pc in sites:
                        yield depth,0,(),pc
    elif loop.bool_slots and 64<=large<limit and loop.transition.num_args()==1:
        # Just beyond a large comparison. Try a run of k active steps and a
        # reset, where k is a smaller literal. The final frame stays free.
        small = [k for k in loop.constants if 2<k<=32 and k*4<=large]
        if small:
            free = tuple(controls(loop))
            if 1<=len(free)<=4:
                for bit in reversed(free):
                    yield large+1,min(small)+1,free,bit


def exact(loop, plan, budget, deadline):
    depth, period, inputs, active = plan
    solver = z3.Solver(ctx=loop.guard.ctx)
    solver.add(loop.precondition)
    step = z3.simplify(z3.And(loop.guard,loop.transition))
    if not period:
        tag = z3.IntVal(active,ctx=step.ctx)
        solver.add(loop.state[0]==tag)
        step = z3.simplify(z3.substitute(step,(loop.state[0],tag),(loop.next_state[0],tag)))
    frames = [loop.state]
    for i in range(depth):
        budget.remaining_ms(deadline)
        x = frames[-1]
        y = tuple(z3.FreshInt("deep",ctx=step.ctx) for _ in x)
        if not period:
            y = (x[0],)+y[1:]
        solver.add(z3.substitute(step,*zip(loop.state+loop.next_state,x+y)))
        if period:
            for bit in inputs:
                solver.add(x[bit]==int(bit==active and i%period!=period-1))
        frames.append(y)
    bad = z3.And(loop.exit_condition,z3.Not(loop.postcondition))
    solver.add(z3.substitute(bad,*zip(loop.state,frames[-1])))
    if budget.check(solver,"verification",deadline=deadline)!=z3.sat:
        return None
    model = solver.model()
    points = []
    for row in frames:
        budget.remaining_ms(deadline)
        points.append(tuple(model.eval(x,model_completion=True).as_long() for x in row))
    return points


def probe(loop, bound, budget, stats, *, long_probe=False):
    start = monotonic()
    end = start+min(3.,.36*(budget.deadline-start))
    for plan in plans(loop,bound):
        if end-monotonic()<.08:
            break
        item = dict(depth=plan[0],period=plan[1],inputs=plan[2],active=plan[3])
        stats.append(item)
        try:
            # Give long periodic witnesses more of the same total probe budget.
            cap = 2.75 if long_probe and plan[1] and plan[0]>=256 else 2.
            points = exact(loop,plan,budget,min(end,monotonic()+cap))
            if points is None:
                item["result"] = "restricted unsat"
                continue
            before = monotonic()
            try:
                trace = certify(loop,points,"bmc",budget)
            finally:
                item["replay_ms"] = round(1000*(monotonic()-before),3)
            item["result"] = "verified"
            return trace
        except (SearchStopped, ValueError, z3.Z3Exception) as exc:
            item["result"] = str(exc)[:120]
    return None
