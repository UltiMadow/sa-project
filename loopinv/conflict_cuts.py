"""Rank local cuts by replaying the rounded joins that admitted path demands."""
from itertools import islice

from .separators import Bound, Clause, additional, pairs


def excludes(bank, cut, points, target):
    """After the split, can target's side still cover target in the zone domain?"""
    side = cut.holds(target)
    group = [bank.vector(p) for p in points if cut.holds(p) == side]
    if not group:
        return True
    return any(v > max(col) for v, col in zip(bank.vector(target), zip(*group), strict=True))


def candidates(bank, points, target, budget):
    # Test omitted control bits even when neither side alone fits all positives.
    for i in sorted(set(bank.loop.bool_slots)-set(bank.bits)):
        yield Clause((Bound(i, None, 0),), "bit")
    for clauses in (additional(bank.loop, bank, points, target, budget),
                    pairs(bank, points, target, budget)):
        for clause in islice(clauses, 12):
            if len(clause.atoms) > 1:
                for atom in clause.atoms:
                    yield Clause((atom,), "guard")
            yield clause


def best(bank, links, budget, stats):
    # links are newest first. Estimate how many observed conflicts disappear
    # and how many additional non-empty cells the choice would introduce.
    choice = None
    seen = set()
    for points, demand in links[:3]:
        for clause in candidates(bank, points, demand, budget):
            if clause.atoms in seen:
                continue
            budget.remaining_ms()
            seen.add(clause.atoms)
            stats["ranked_options"] += 1
            cleared = [excludes(bank, clause, ps, d) for ps, d in links]
            if not any(cleared):
                continue
            fragmented = sum(len({clause.holds(p) for p in ps}) > 1 for ps, _ in links)
            score = (sum(cleared), cleared[0], -fragmented, -len(clause.atoms), clause.kind == "bit")
            if choice is None or score > choice[0]:
                choice = score, clause
            if score[0] == len(links) and not fragmented and len(clause.atoms) == 1:
                return choice
    return choice


def proposals(history, path, budget, stats):
    grouped = {}
    bank = history.bank
    for link in reversed(path):
        budget.remaining_ms()
        base = link.version.key[:len(bank.bits)]
        if base not in grouped and len(grouped) >= 8:
            continue
        points = history.supports(link, at_use=True)
        if points and link.demand not in points and len(grouped.get(base, ())) < 6:
            grouped.setdefault(base, []).append((points, link.demand))
    ranked = []
    for base, links in grouped.items():
        choice = best(bank, links, budget, stats)
        if choice:
            score, clause = choice
            ranked.append((score, base, clause))
    selected = []
    for _, base, clause in sorted(ranked, key=lambda x: x[0], reverse=True)[:2]:
        selected.append((base, clause))
        stats["chosen_bits"] += int(clause.kind == "bit")
        stats["chosen_pairs"] += int(len(clause.atoms) > 1)
    return selected
