"""Guarded polynomial candidates learned from short paths and checked by induction."""
from collections import defaultdict,deque
from itertools import combinations_with_replacement
from time import monotonic

import z3

from .algebra import nullspace
from .ice import Budget,SearchStopped
from .locations import violation
from .quadratic_summary import expression
from .synthesis import state_values

REASON = "sampled polynomial summaries verified on original edges"


def input_axes(fact, frame, budget):
    """Project an entry relation onto a basis of its affine hull.

    Each model outside the current span increases the rank. A projection onto
    the pivot columns is injective on the span, including disconnected facts.
    """
    solver = z3.Solver()
    solver.add(fact)
    rows = []
    terms = (1, *frame)
    while True:
        if budget.check(solver, "generation") != z3.sat:
            if not rows:
                return ()
            break
        rows.append((1, *state_values(solver.model(), frame)))
        equations = nullspace(rows, len(terms))
        if not equations:
            return tuple(frame)
        solver.add(z3.Or(*(expression(eq, terms) != 0 for eq in equations)))
    dependent = {max(i for i, c in enumerate(eq) if c) for eq in equations}
    return tuple(x for i, x in enumerate(frame, 1) if i not in dependent)


def samples(graph,budget,*,independent=False,stats=None):
    """Explore bounded seeds. Missing inputs and edges are challenged afterwards."""
    points = {i:set() for i in graph.live}
    changes = {i:[set() for _ in range(n)] for i,n in graph.live.items()}
    outgoing = defaultdict(list)
    todo = deque()
    for (i,j),edge in graph.edges.items():
        if j is not None:
            solver = z3.Solver()
            solver.add(edge)
            outgoing[i].append((j,solver))
    todo.append((None,(),0))
    while todo:
        i,before,depth = todo.popleft()
        if depth>=20:
            continue
        for j,solver in outgoing[i]:
            if len(points[j])>=96:
                continue
            solver.push()
            try:
                if before:
                    solver.add(*(x==v for x,v in zip(graph.x,before)))
                if i!=j and not independent:
                    solver.add(*(z3.And(x>=-16,x<=48) for x in graph.y))
                if i is None:
                    axes = graph.y
                    if independent:
                        axes = input_axes(graph.edges[i,j], graph.y, budget)
                        if stats is not None:
                            stats.setdefault("sample_dimensions", {})[j] = len(axes)
                    if axes:
                        solver.add(*(z3.And(x>=-2,x<=5) for x in axes))
                for _ in range(36 if i is None else 1 if i==j else 4):
                    if budget.check(solver,"generation")!=z3.sat:
                        break
                    after = state_values(solver.model(),graph.y)
                    if independent and any(v.bit_length() > 96 for v in after):
                        break
                    if i==j:
                        for k,ds in enumerate(changes[i]):
                            ds.add(after[k]-before[k])
                    if after not in points[j]:
                        points[j].add(after)
                        todo.append((j,after,depth+1))
                    if i!=j:
                        solver.add(z3.Or(*(x!=v for x,v in zip(graph.y,after))))
            finally:
                solver.pop()
    axes = {i:tuple(k for k,d in enumerate(row) if len(d)==1 and 0 not in d)[:2]
            for i,row in changes.items()}
    return points,axes


def fit(frame,rows,products,budget,*,ranked=False,stats=None,lean=False):
    """Eliminate affine-dependent coordinates before forming products."""
    n = len(frame)
    # Redundant rows can still be the sole witness of a negative coordinate.
    # Keep them for signs and exploration, reduce only the equalities.
    selected = rows
    if ranked:
        from .rank_samples import basis
        selected = basis(rows,n,products)
    if stats is not None:
        stats["fit_rows"] = stats.get("fit_rows",0)+len(rows)
        stats["fit_kept"] = stats.get("fit_kept",0)+len(selected)
    linear = [(1,*p[:n]) for p in selected]
    relations = nullspace(linear,n+1)
    dependent = {max(i for i,c in enumerate(eq) if c)-1 for eq in relations}
    free = [i for i in range(n) if i not in dependent]
    pairs = [(i,j) for i,j in combinations_with_replacement(free,2) if products or i==j]
    def lift(p):
        return (1,*p[:n],*(p[i]*p[j] for i,j in pairs))
    terms = lift(frame)
    budget.remaining_ms()
    eqs = nullspace([lift(p) for p in selected],len(terms))
    constraints = [expression(eq,terms)==0 for eq in eqs]
    # The basis fixes every constant coordinate and every identical pair.
    # Their sign atoms follow from the equalities and the first occurrence.
    signatures = set()
    for k,x in enumerate(frame):
        if lean:
            column = tuple(p[k] for p in selected)
            if len(set(column)) == 1 or column in signatures:
                if stats is not None:
                    stats["omitted_signs"] = stats.get("omitted_signs",0)+1
                continue
            signatures.add(column)
        if all(p[k]>=0 for p in rows):
            constraints.append(x>=0)
        elif all(p[k]<=0 for p in rows):
            constraints.append(x<=0)
    return z3.And(*constraints) if constraints else z3.BoolVal(True)


def candidate(graph,i,points,axes,products,budget,*,ranked=False,stats=None,lean=False):
    cells = defaultdict(list)
    for point in sorted(points):
        cells[tuple(point[k]>=0 for k in axes)].append(point)
    terms = []
    for key,rows in cells.items():
        guard = [graph.x[k]>=0 if sign else graph.x[k]<0 for k,sign in zip(axes,key)]
        terms.append(z3.And(*guard,fit(graph.x[:graph.live[i]],rows,products,budget,ranked=ranked,stats=stats,lean=lean)))
    return z3.simplify(z3.Or(*terms)) if terms else z3.BoolVal(False)


def learn(graph,budget,stats,*,products=None,partition=True,independent=False,ranked=False,lean=False):
    if not graph.live or len(graph.live)>5 or len(graph.x)>5:
        raise SearchStopped("sample size")
    points,axes = (samples(graph,budget,independent=True,stats=stats) if independent
                   else samples(graph,budget))
    # Several moving counters favour separate square recurrences. With a
    # single counter, preserve products with invariant parameters as well.
    if products is None:
        products = max(map(len,axes.values()))<2
    stats["sample_products"] = products
    if not partition:
        axes = dict.fromkeys(graph.live,())
    stats.update(sample_points=sum(map(len,points.values())),sample_axes=axes,sample_repairs=0)
    inv = {}
    for _ in range(16):
        for i in graph.live:
            if i not in inv:
                start = monotonic()
                inv[i] = candidate(graph,i,points[i],axes[i],products,budget,ranked=ranked,stats=stats,lean=lean)
                stats["fit_ms"] = stats.get("fit_ms",0)+1000*(monotonic()-start)
        # Learn only from a violated fact or implication, never assume a
        # sampled path gives complete coverage of any predicate.
        failed = violation(graph,inv,budget,goals=False)
        if failed is None:
            # The exact same hypothesis has just passed all facts and steps.
            return inv if violation(graph,inv,budget,only_goals=lean) is None else None
        _,(i,point) = failed
        if point in points[i] or max(abs(v).bit_length() for v in point)>96:
            raise SearchStopped("unusable sample")
        points[i].add(point)
        del inv[i]
        stats["sample_repairs"] += 1
    return None


def attempt(graph,wall,stats,*,profile=None,limit_ms=1500,**options):
    if profile in ("input-hull", "rank-hull", "lean-hull"):
        options.update(independent=True, ranked=profile!="input-hull", lean=profile=="lean-hull")
    start = monotonic()
    budget = Budget(min(1500,limit_ms))
    budget.deadline = min(budget.deadline,wall.deadline-.85)
    try:
        budget.remaining_ms()
        inv = learn(graph,budget,stats,**options)
        if inv is None:
            stats["sample_stop"] = "unproved"
            return None
        text = graph.certificate(inv,budget,relation_model=True)
        stats["sample_stop"] = "proved"
        return REASON,text
    except (SearchStopped,ValueError,z3.Z3Exception,RecursionError) as exc:
        stats["sample_stop"] = str(exc)[:100]
        return None
    finally:
        stats["sample_ms"] = round(1000*(monotonic()-start),3)
        stats["queries"] += sum(budget.queries.values())
