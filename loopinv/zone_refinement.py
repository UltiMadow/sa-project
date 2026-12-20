"""Conflict-directed local partitions for Boolean-context ICE."""

from time import monotonic

import z3

from .bmc import Unrolling
from .contexts import Regions, refine
from .ice import Counterexample, SearchStopped
from .provenance import History, Recorder
from .separators import additional, filter_reachable, pairs


class Partitioned(Regions):
    """Both sides of a separator are allowed. Each learns its own zone."""

    def __init__(self, loop, bits, splits):
        super().__init__(loop, (), cache_atoms=True)
        self.loop = loop
        self.bits = bits
        self.splits = splits

    def key(self, point):
        base = super().key(point)
        return base + tuple(int(c.holds(point)) for c in self.splits.get(base, ()))

    def guards(self, frame, key):
        base = key[:len(self.bits)]
        for clause, side in zip(self.splits.get(base,()), key[len(base):],strict=True):
            atom = clause.encode(self.frames[frame])
            yield atom if side else z3.Not(atom)

    def _encode(self, frame, key, vector):
        main = super()._encode(frame,key,vector)
        return z3.And(main,*self.guards(frame,key)) if len(key)>len(self.bits) else main


def spurious(history, path, budget):
    # Use the whole region at each frame, not its selected representative.
    loop, bank = history.loop,history.bank
    search = Unrolling(loop)
    for i,link in enumerate(path):
        budget.remaining_ms()
        if i:
            search.extend()
        item = link.version
        region = bank._encode(0,item.key,item.levels)
        search.solver.add(z3.substitute(region,*zip(loop.state,search.states[-1])))
    return search.probe(budget,final=True) is None


def select(history, budget, mode, stats, cache=None):
    path = history.path()
    if not spurious(history,path,budget):
        # Leave error certification and depth limits to the normal portfolio.
        stats["halt"] = "feasible path"
        return None
    bank,loop = history.bank,history.loop
    # Prefer the latest actionable conflict (nearest the bad state).
    for depth in reversed(range(len(path))):
        link = path[depth]
        points = history.supports(link,at_use=True)
        target = link.demand
        if target in points:
            continue
        budget.remaining_ms()
        key = link.version.key
        base = key[:len(bank.bits)]
        options = list(pairs(bank,points,target,budget))
        if mode != "zone-pairs":
            options.extend(additional(loop,bank,points,target,budget))
        if not options:
            continue
        guard = z3.And(*(loop.state[i]==v for i,v in zip(bank.bits,base)),
                       *bank.guards(0,key))
        if mode == "zone-deep":
            options.sort(key=lambda c: (len(c.atoms),c.kind!="bit"))
        if mode == "zone-raw":
            chosen = options[0]
        else:
            metrics = {}
            chosen = filter_reachable(loop,guard,options,depth,budget,metrics,cache=cache)
            stats["rejected"] += metrics["rejected"]
        if chosen:
            return base, chosen
    stats["halt"] = "no separator"
    return None


def refine_again(loop, log, budget, stats, mode):
    splits = {}
    reuse = None
    ranked = mode == "conflict"
    if ranked:
        stats.update(ranked_options=0,chosen_bits=0,chosen_pairs=0)
    if mode == "delta" or ranked:
        from .delta_partition import DeltaPartitioned
        reuse = DeltaPartitioned(loop,tuple(log["bits"]),splits,stats)
    batched = mode == "batch" or reuse is not None
    if batched:
        mode = "zone-deep"
        stats["batch_added"] = 0
    cache = None
    if mode=="prefix":
        from .prefix_filter import PrefixFilter
        cache = PrefixFilter(loop,stats)
        mode = "zone-deep"
    stats.update(restarts=0,rejected=0,clauses=[])
    for _ in range(24 if mode == "zone-deep" else 8):
        budget.remaining_ms()
        bits = tuple(log["bits"])
        bank = reuse.reset() if reuse is not None else Partitioned(loop,bits,splits)
        history = History(loop,log,bank=bank)
        if batched:
            from .batch_partition import proposals
            path = history.path()
            if not spurious(history,path,budget):
                stats["halt"] = "feasible path"
                return None
            if ranked:
                from .conflict_cuts import proposals as choose_cuts
                choices = choose_cuts(history,path,budget,stats)
            else:
                choices = proposals(history,path,budget)
            if not choices:
                stats["halt"] = "no separator"
                return None
            stats["batch_added"] += len(choices)
        else:
            choice = select(history,budget,mode,stats,cache)
            if choice is None:
                return None
            choices = [choice]
        for base,clause in choices:
            splits.setdefault(base,[]).append(clause)
            stats["clauses"].append([base, clause.kind, clause.text()])
        stats["restarts"] += 1
        # Recompute implication closure in the new domain. No old abstract
        # successor is an unconditional fact. Fresh queries check omitted edges.
        seeds = [Counterexample("initialization",e.point) if e.source is None
                 else Counterexample("preservation",e.source,e.point) for e in history.events]
        seeds.append(Counterexample("exit",history.bad))
        rec = Recorder()
        phase = {}
        proof = refine(loop,seeds,budget,phase,cache_certificate=True,cache_atoms=True,
                       provenance=rec, regions=reuse.reset() if reuse is not None else Partitioned(loop,bits,splits))
        stats["halt"] = phase["stop"]
        if proof:
            return "local partitions verified all three conditions", proof[1]
        log = rec.log
        if not log["collision"]:
            return None
    stats["halt"] = "restart limit"
    return None


def attempt(loop, log, parent, stats, mode):
    from .ice import Budget
    start = monotonic()
    budget = Budget(2000)
    budget.deadline = min(parent.deadline-.65,budget.deadline)
    try:
        return refine_again(loop,log,budget,stats,mode)
    except (ValueError, SearchStopped, z3.Z3Exception, RecursionError) as exc:
        stats["halt"] = str(exc)[:120]
        return None
    finally:
        stats["elapsed_ms"] = round(1000*(monotonic()-start),3)
        for name,n in budget.queries.items():
            parent.queries[name] += n
