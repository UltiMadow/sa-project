"""Forward images for a DAG of constant-translation self-loops over integers."""

from time import monotonic

import z3

from .component_summary import components
from .ice import Budget, SearchStopped
from .locations import Graph, project, rename, sat_model, violation
from .relational import nodes
from .synthesis import state_values

REASON = "translation closure verified on original edges"


def displacement(graph,step,budget):
    """A sample proposes the displacement. A second query must establish uniqueness."""
    model = sat_model(step,budget)
    if model is None:
        return None
    delta = tuple(b-a for a,b in zip(state_values(model,graph.x),state_values(model,graph.y)))
    differs = z3.Or(*(y!=x+d for x,y,d in zip(graph.x,graph.y,delta)))
    if sat_model(z3.And(step,differs),budget) is not None:
        raise SearchStopped("nonuniform displacement")
    return delta


def closure(graph,entry,step,delta,budget):
    """End x is reachable after n steps iff x-n*d is an entry and no step is blocked."""
    if not delta or not any(delta):
        return entry
    n,t = z3.FreshInt("count"),z3.FreshInt("offset")

    def earlier(distance):
        return tuple(x-distance*d if d else x for x,d in zip(graph.x,delta))

    # Check every edge, including disequalities in the interior. Using only
    # endpoints would allow jumping across a break. At n=0 no step is needed.
    enabled = z3.simplify(z3.substitute(step,*zip(graph.x+graph.y,earlier(t+1)+earlier(t))))
    blocked = project(z3.And(t>=0,t<n,z3.Not(enabled)),[t],budget)
    origin = rename(entry,graph.x,earlier(n))
    return project(z3.And(n>=0,origin,z3.Not(blocked)),[n],budget)


def enumerate_moves(graph,step,budget,limit=3):
    """Return all displacement vectors, or None for a non-enumerated relation."""
    remaining = step
    moves = []
    while True:
        model = sat_model(remaining,budget)
        if model is None:
            return sorted(moves)
        if len(moves)>=limit:
            return None
        delta = tuple(b-a for a,b in zip(state_values(model,graph.x),state_values(model,graph.y)))
        moves.append(delta)
        differs = z3.Or(*(y!=x+d for x,y,d in zip(graph.x,graph.y,delta)))
        remaining = z3.And(remaining,differs)


def tail(graph,entry,step,budget):
    """Keep entry separate from all positive-length paths, e.g. after a reset.

    Start with a singleton successor. Relax a coordinate when a transition
    out of entry or the current box challenges it. No descent is required.
    """
    model = sat_model(z3.And(entry,step),budget)
    if model is None:
        return entry
    fixed = dict(enumerate(state_values(model,graph.y)))
    while fixed:
        box = z3.And(*(graph.x[i]==c for i,c in fixed.items()))
        outside = z3.Or(*(graph.y[i]!=c for i,c in fixed.items()))
        model = sat_model(z3.And(z3.Or(entry,box),step,outside),budget)
        if model is None:
            return z3.Or(entry,box)
        point = state_values(model,graph.y)
        fixed = {i:c for i,c in fixed.items() if point[i]==c}
    raise SearchStopped("no constant tail")


def propagate(graph,budget,stats,*,finite_moves=False):
    if not graph.live or len(graph.live)>8 or len(graph.x)>8:
        raise SearchStopped("size")
    order = list(components(graph))
    if any(len(group)!=1 for group in order):
        raise SearchStopped("cross-location cycle")
    steps = {i:body for (i,j),body in graph.edges.items() if i==j and i is not None}
    if not steps:
        raise SearchStopped("no self-loop")
    if finite_moves:
        moves = {}
        for i,body in steps.items():
            moves[i] = enumerate_moves(graph,body,budget)
            if moves[i] is None and any(u==i and v not in (None,i) for u,v in graph.edges):
                raise SearchStopped("nonuniform intermediate step")
        stats["branch_locations"] = sum(len(ds or ())>1 for ds in moves.values())
    else:
        moves = {i:[displacement(graph,body,budget)] for i,body in steps.items()}
    stats["translations"] = len(moves)
    inv = {}
    for group in order:
        i, = group
        budget.remaining_ms()
        arrivals = []
        for (u,v),body in graph.edges.items():
            if v!=i or u==i:
                continue
            image = body if u is None else project(z3.And(inv[u],body),graph.x,budget)
            arrivals.append(rename(image,graph.y,graph.x))
        entry = z3.simplify(z3.Or(*arrivals)) if arrivals else z3.BoolVal(False)
        result = entry
        if moves.get(i,()) is None:
            stats["constant_tail"] = True
            result = tail(graph,entry,steps[i],budget)
        else:
            # Try one canonical block order d1* d2* ... . This may miss
            # interleavings. The final induction query still uses every edge.
            for delta in moves.get(i,()):
                result = closure(graph,result,steps[i],delta,budget)
        # Padding registers are zero in the CHC layout, not relation arguments.
        padding = graph.x[graph.live[i]:]
        inv[i] = z3.simplify(rename(result,padding,(z3.IntVal(0),)*len(padding)))
        for j,_ in enumerate(nodes([inv[i]])):
            if j>4096:
                raise SearchStopped("image size")
            if j%128==0:
                budget.remaining_ms()
    if violation(graph,inv,budget) is not None:
        raise SearchStopped("image rejected")
    return inv


def attempt(loop,parent,stats,*,finite_moves=False):
    start = monotonic()
    budget = Budget(650)
    budget.deadline = min(budget.deadline,parent.deadline-.5)
    try:
        budget.remaining_ms()
        if finite_moves and max(loop.relation_arities,default=0)>8:
            raise SearchStopped("size")
        graph = Graph(loop)
        graph.compress(budget)
        inv = propagate(graph,budget,stats,finite_moves=finite_moves)
        text = graph.certificate(inv,budget,relation_model=True)
        stats["translation_stop"] = "proved"
        if stats.get("branch_locations") or stats.get("constant_tail"):
            return "branch closure verified on original edges",text
        return REASON,text
    except (SearchStopped,ValueError,z3.Z3Exception,RecursionError) as exc:
        stats["translation_stop"] = str(exc)[:100]
        return None
    finally:
        stats["translation_ms"] = round(1000*(monotonic()-start),3)
        stats["queries"] += sum(budget.queries.values())
