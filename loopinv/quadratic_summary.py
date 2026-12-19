"""Checked SCC summaries from integer points lifted to degree two."""
from itertools import combinations
from time import monotonic

import z3

from .algebra import nullspace
from .component_summary import components
from .ice import Budget, SearchStopped, dot
from .locations import rename, sat_model, violation
from .synthesis import state_values

REASON = "quadratic summaries verified on original edges"


def lift(xs,products=False):
    # Order the constant and original coordinates first, so affine relations
    # are still visible when the feature basis includes dependent squares.
    squares = tuple(x*x for x in xs)
    cross = tuple(x*y for x,y in combinations(xs,2)) if products else ()
    return (1,*xs,*squares,*cross)


def expression(coefficients,terms):
    return sum(c*t for c,t in zip(coefficients,terms,strict=True) if c)


def conserved(graph,i,budget):
    """Infer a basis of quadratic expressions unchanged by a location's loop."""
    n = graph.live[i]
    edge = graph.edges.get((i,i))
    if edge is None or n<2:
        return []
    x,y = graph.x[:n],graph.y[:n]
    diff = tuple(b-a for a,b in zip(lift(x)[1:],lift(y)[1:]))
    changes = []
    while True:
        basis = nullspace(changes,len(diff))
        if not basis:
            return []
        violation = z3.Or(*(expression(eq,diff)!=0 for eq in basis))
        model = sat_model(z3.And(edge,violation),budget)
        if model is None:
            return [(0,*eq) for eq in basis if any(eq[n:])]
        before,after = lift(state_values(model,x)),lift(state_values(model,y))
        row = tuple(b-a for a,b in zip(before[1:],after[1:]))
        if not any(dot(eq,row) for eq in basis):
            raise SearchStopped("dependent difference")
        changes.append(row)


class Hull:
    def __init__(self,frame,products=False,polynomials=()):
        self.frame = frame
        self.products = products
        self.terms = lift(frame,products)
        self.points = []
        self.equations = []
        self.signs = {(i,s) for i in range(len(frame)) for s in (-1,1)}
        self.bounds = {(eq,s):1 for eq in polynomials for s in (-1,1)}
        self.formula = z3.BoolVal(False)

    def join(self,successor):
        point = successor[:len(self.frame)]
        values = lift(point,self.products)
        if max(abs(v).bit_length() for v in values)>192:
            raise SearchStopped("large quadratic sample")
        # Retain only independent rows. A dependent row can still refute a sign.
        changed = not self.points or any(dot(eq,values) for eq in self.equations)
        if changed:
            self.points.append(values)
            self.equations = nullspace(self.points,len(values))
        signs = {(i,s) for i,s in self.signs if s*point[i]>=0}
        bounds = {}
        for (eq,s),k in self.bounds.items():
            v = s*dot(eq,values)
            if v>=0:
                bounds[eq,s] = min(k,v)
        if not changed and signs==self.signs and bounds==self.bounds:
            raise SearchStopped("unchanged quadratic summary")
        self.signs = signs
        self.bounds = bounds
        clauses = [expression(eq,self.terms)==0 for eq in self.equations]
        clauses.extend(s*expression(eq,self.terms)>=k for (eq,s),k in bounds.items())
        clauses.extend(s*self.frame[i]>=0 for i,s in sorted(self.signs))
        self.formula = z3.simplify(z3.And(*clauses)) if clauses else z3.BoolVal(True)


def learn(graph,budget,stats,*,products=False,potentials=False):
    if not graph.live or len(graph.live)>6 or len(graph.x)>6:
        raise SearchStopped("quadratic size")
    banks = {i:Hull(graph.x[:n],products,conserved(graph,i,budget) if potentials else ())
             for i,n in graph.live.items()}
    for group in components(graph):
        edges = [(i,j,edge) for (i,j),edge in graph.edges.items() if j in group]
        while True:
            changed = False
            for i,j,edge in edges:
                budget.remaining_ms()
                before = banks[i].formula if i is not None else z3.BoolVal(True)
                if z3.is_false(before):
                    continue
                after = rename(banks[j].formula,graph.x,graph.y)
                model = sat_model(z3.And(before,edge,z3.Not(after)),budget)
                if model is not None:
                    banks[j].join(state_values(model,graph.y))
                    stats["quadratic_joins"] = stats.get("quadratic_joins",0)+1
                    changed = True
            if not changed:
                break
    inv = {i:b.formula for i,b in banks.items()}
    return inv if violation(graph,inv,budget) is None else None


def attempt(graph,wall,stats):
    start = monotonic()
    budget = Budget(1200)
    budget.deadline = min(budget.deadline,wall.deadline-.8)
    try:
        for mode in ("squares","potentials","products"):
            budget.remaining_ms()
            stats["quadratic_mode"] = mode
            inv = learn(graph,budget,stats,products=mode=="products",potentials=mode=="potentials")
            if inv is not None:
                text = graph.certificate(inv,budget,relation_model=True)
                stats["quadratic_stop"] = "proved"
                return REASON,text
        stats["quadratic_stop"] = "overapproximation"
    except (SearchStopped,ValueError,z3.Z3Exception,RecursionError) as exc:
        stats["quadratic_stop"] = str(exc)[:100]
    finally:
        stats["quadratic_ms"] = round(1000*(monotonic()-start),3)
        stats["queries"] += sum(budget.queries.values())
    return None
