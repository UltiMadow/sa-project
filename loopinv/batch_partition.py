"""Select several local cuts from one infeasible path, without asserting any cut."""
from .separators import Clause,additional,pairs


def choose(bank,points,target,budget):
    """Prefer an atom covering a balanced subset if splitting a disjunction.

    A two-atom separator covers all support points and neither atom covers
    the demand. Splitting on its first atom can recover the other bound by
    a fresh join of the remaining supports.
    """
    if not points or target in points:
        return None
    simple = additional(bank.loop,bank,points,target,budget)
    best = None
    for clause in simple:
        if len(clause.atoms)==1:
            return clause
        if best is None:
            best = clause.atoms[0]
    if best is not None:
        return Clause((best,),"guard")
    best_score = -1
    for n,c in enumerate(pairs(bank,points,target,budget)):
        atom = c.atoms[0]
        hits = sum(atom.holds(p) for p in points)
        score = min(hits,len(points)-hits)
        if score>best_score:
            best,best_score = atom,score
        if score*2>=len(points)-1 or n>=63:
            break
    return Clause((best,),"support") if best is not None else None


def proposals(history,path,budget,cap=4):
    bank = history.bank
    pending = {}
    for link in reversed(path):
        budget.remaining_ms()
        base = link.version.key[:len(bank.bits)]
        if base in pending:
            continue
        points = history.supports(link,at_use=True)
        clause = choose(bank,points,link.demand,budget)
        if clause is not None:
            pending[base] = clause
            if len(pending)==cap:
                break
    return list(pending.items())
