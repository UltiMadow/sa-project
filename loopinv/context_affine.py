"""Learn a bounded set of signed linear directions from conflicting supports."""
from bisect import bisect_left
from collections import Counter
from itertools import combinations, product
from time import monotonic

from .delta_partition import DeltaPartitioned


def templates(slots):
    for i,j in combinations(slots,2):
        for a,b in ((1,1),(1,-2),(2,-1),(1,2),(2,1),(1,-3),(3,-1),(3,1),(1,3)):
            yield ((i,a),(j,b))
    for n in (3,4):
        for indices in combinations(slots,n):
            for signs in product((-1,1),repeat=n-1):
                coeffs = (1,*signs)
                yield tuple(zip(indices,coeffs))
                if n == 3:
                    for k in range(n):
                        yield tuple((i,c*2 if j==k else c)
                                    for j,(i,c) in enumerate(zip(indices,coeffs)))


def value(form, point):
    return sum(point[i]*a for i,a in form)


def fit(bank, failures, budget):
    """Score by the number of covered demands separated from all their supports."""
    until = min(budget.deadline-.25,monotonic()+.15)
    slots = [i for i,j in bank.axes if j is None]
    examples = [(pts,t) for pts,t in failures if 1<len(pts)<=80][:6]
    if not examples:
        return []
    relevance = Counter()
    for pts,t in examples:
        for i in slots:
            relevance[i] += sum(p[i]!=t[i] for p in pts)
    active = sorted(sorted(slots,key=lambda i:-relevance[i])[:7])
    choices = []
    for n,form in enumerate(templates(active)):
        if n%16 == 0:
            budget.remaining_ms()
            if monotonic()>until:
                break
        edges, equal = [], 0
        for points,target in examples:
            x = value(form,target)
            values = [value(form,p) for p in points]
            lo,hi = min(values),max(values)
            if lo <= x <= hi:
                continue
            edges.append(lo if x<lo else hi)
            equal += int(lo==hi)
        if edges:
            edge = min(edges,key=abs)
            score = (-len(edges),-equal,abs(edge),sum(abs(w) for _,w in form),form)
            choices.append((score,form,edge))
    return [(f,e) for _,f,e in sorted(choices)[:8]]


class LinearRegions(DeltaPartitioned):
    def __init__(self, old, learned, stats):
        super().__init__(old.loop,old.bits,old.splits,stats)
        self.capacity, self.factor = old.capacity, True
        self.directions = tuple(f for f,_ in learned)
        # Keep the old atom order and append both signs of each new form.
        self.cuts = sorted(set(old.cuts) | {v for _,k in learned for v in (k,-k)})
        for terms,state in zip(self.exprs,self.frames,strict=True):
            for form in self.directions:
                term = value(form,state)
                terms.extend((term,-term))
        self.atoms = [({}, [[None]*len(self.cuts) for _ in frame]) for frame in self.exprs]
        self.affine_cache = {}

    def vector(self, point):
        key = tuple(point)
        if key in self.affine_cache:
            return self.affine_cache[key]
        coords = (value(form,point) for form in self.directions)
        vec = super().vector(point)+tuple(bisect_left(self.cuts,x) for t in coords for x in (t,-t))
        if len(self.affine_cache)<4096:
            self.affine_cache[key] = vec
        return vec


def augment(bank, failures, budget, stats, *, extra=()):
    learned = fit(bank, failures, budget)
    if not learned:
        return None
    if extra:
        known = {f for f,_ in learned}
        # Zero is already a cut. Supplement the template basis without
        # changing any threshold or removing the original top eight.
        learned.extend((f,0) for f in extra if f not in known)
        stats["supplemental"] = len(learned)-len(known)
    stats["directions"] = learned
    return LinearRegions(bank, learned, stats)
