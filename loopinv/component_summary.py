"""Forward SCC summaries for small networks of linear Horn clauses."""

from bisect import bisect_left
from itertools import combinations
from math import gcd

import z3

from .algebra import nullspace
from .ice import dot, SearchStopped
from .locations import rename, violation
from .ranked import witness
from .synthesis import state_values

REASON = "component summaries verified all original edges"


def components(graph):
    """Topological SCC order on a bounded cutpoint graph (including isolated nodes)."""
    remaining = set(graph.live)
    reach = {v:{v} for v in remaining}
    for i,j in graph.edges:
        if i is not None and j is not None:
            reach[i].add(j)
    for v in sorted(remaining):
        for i in remaining:
            if v in reach[i]:
                reach[i].update(reach[v])
    while remaining:
        # Descendant sets strictly shrink along inter-component edges.
        v = min(remaining,key=lambda i:(-len(reach[i]),i))
        group = {u for u in remaining if u in reach[v] and v in reach[u]}
        remaining -= group
        yield group


class Summary:
    """Join abstract successors in affine, finite octagonal and strided domains."""

    def __init__(self, frame, cuts):
        self.x = frame
        self.cuts = cuts
        self.origin = None
        self.basis = []
        self.equations = []
        self.steps = [0]*len(frame)
        self.axes = [(i,None,1) for i in range(len(frame))]
        self.axes.extend((i,j,s) for i,j in combinations(range(len(frame)),2) for s in (-1,1))
        self.exprs = self.vector(frame)
        self.levels = [-1]*len(self.exprs)
        self.formula = z3.BoolVal(False)

    def vector(self, point):
        values = (point[i] if j is None else point[i]+s*point[j] for i,j,s in self.axes)
        return [v for x in values for v in (x,-x)]

    def join(self, point):
        point = point[:len(self.x)]
        if self.origin is None:
            self.origin = point
            self.equations = nullspace([],len(self.x))
        diff = tuple(x-y for x,y in zip(point,self.origin))
        if any(dot(eq,diff) for eq in self.equations):
            self.basis.append(diff)
            self.equations = nullspace(self.basis,len(point))
        self.steps = [gcd(step,v) for step,v in zip(self.steps,diff)]
        self.levels = [max(k,bisect_left(self.cuts,x)) for k,x in zip(self.levels,self.vector(point))]
        clauses = [sum(c*x for c,x in zip(eq,self.x) if c)==dot(eq,self.origin) for eq in self.equations]
        clauses.extend((x-v)%d==0 for x,v,d in zip(self.x,self.origin,self.steps) if d>1)
        clauses.extend(x<=self.cuts[k] for x,k in zip(self.exprs,self.levels) if k<len(self.cuts))
        self.formula = z3.simplify(z3.And(*clauses)) if clauses else z3.BoolVal(True)


def learn(graph, budget, stats):
    if len(graph.live)>12 or max(graph.live.values(),default=0)>8:
        return None
    small = {0,1,2,*sorted(graph.loop.constants,key=lambda v:(abs(v),v))[:16]}
    cuts = sorted({a-b for a in small for b in small})
    banks = {i:Summary(graph.x[:n],cuts) for i,n in graph.live.items()}
    stats.update(components=0,summary_joins=0)
    for group in components(graph):
        stats["components"] += 1
        edges = []
        for (i,j),body in graph.edges.items():
            if j in group:
                s = z3.Solver()
                s.add(body)
                edges.append((i,j,s))
        # Complete a component before exposing its outputs to downstream loops.
        while True:
            changed = False
            for i,j,s in edges:
                before = banks[i].formula if i is not None else z3.BoolVal(True)
                if z3.is_false(before):
                    continue
                after = rename(banks[j].formula,graph.x,graph.y)
                model = witness(s,budget,before,z3.Not(after))
                if model is not None:
                    stats["summary_joins"] += 1
                    if stats["summary_joins"]>256:
                        raise SearchStopped("summary join limit")
                    banks[j].join(state_values(model,graph.y))
                    changed = True
            if not changed:
                break
    inv = {i:b.formula for i,b in banks.items()}
    return inv if violation(graph,inv,budget) is None else None
