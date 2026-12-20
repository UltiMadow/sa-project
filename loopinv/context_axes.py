"""Choose missing coordinates and thresholds from a finite collision history."""
from collections import Counter
from itertools import combinations

from .delta_partition import DeltaPartitioned


def proposals(bank, failures, budget):
    """Count distinctions lost to projection or outward rounding on a causal path."""
    visible = [i for i,j in bank.axes if j is None]
    hidden = [i for i in range(len(bank.loop.state)) if i not in bank.loop.bool_slots and i not in visible]
    axes, limits = Counter(), Counter()
    for points, demand in failures[:32]:
        budget.remaining_ms()
        wanted = bank.vector(demand)
        for point in points:
            weight = 4 if bank.vector(point)==wanted else 1
            for i in hidden:
                if point[i]!=demand[i]:
                    axes[i] += weight
        for col,(i,j) in enumerate(bank.axes):
            values = [p[i] if j is None else p[i]-p[j] for p in points]
            target = demand[i] if j is None else demand[i]-demand[j]
            for sign,k in ((1,2*col),(-1,2*col+1)):
                level = wanted[k]
                edge = max(values) if sign==1 else -min(values)
                if edge < sign*target and (not level or bank.cuts[level-1]<edge):
                    limits[edge] += 1
                    limits[sign*target-1] += 1
    return visible, axes, limits


def expand(history, failures, budget, stats):
    old = history.bank
    visible, axes, limits = proposals(old,failures,budget)
    chosen = [i for i,_ in axes.most_common(2)]
    # Avoid multiplying the lattice height and dimension in the same restart.
    offsets = [] if chosen else [k for k,_ in limits.most_common(8)]
    if not chosen and not offsets:
        return None
    bank = DeltaPartitioned(old.loop,old.bits,old.splits,stats)
    bank.capacity, bank.factor = old.capacity, True
    if chosen:
        bank.axes = list(combinations([*visible,*chosen,None],2))
        for n, frame in enumerate(bank.frames):
            values = (frame[i] if j is None else frame[i]-frame[j] for i,j in bank.axes)
            bank.exprs[n] = [term for v in values for term in (v,-v)]
    if offsets:
        # Neighbours of program constants frequently delimit adjacent control phases.
        cuts = set(bank.cuts) | set(range(-8,9))
        for c in sorted(set(bank.loop.constants),key=lambda n:(abs(n),n))[:16]:
            cuts.update([c-1,c,c+1])
        cuts.update(offsets)
        bank.cuts = sorted(cuts | {-c for c in cuts})
    bank.atoms = [({}, [[None]*len(bank.cuts) for _ in frame]) for frame in bank.exprs]
    stats.update(axes=chosen, thresholds=offsets, new_limits=len(bank.cuts)-len(old.cuts))
    return bank
