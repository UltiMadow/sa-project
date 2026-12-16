"""Independent SMT checks of projected updates, discarded pairs and forced increments."""

import json
from collections import Counter

import z3

from loopinv.ice import dot
from loopinv.relations import plan, projections


def _refute(formula, what):
    solver = z3.Solver()
    solver.set(timeout=2000)
    solver.add(formula)
    if solver.check() != z3.unsat:
        raise ValueError(f"unverified {what}")


def check_update(loop, p):
    before, after = dot(p.normal, loop.state), dot(p.normal, loop.next_state)
    choices = [after == before+d for d in p.increments] + [after == r for r in p.resets]
    _refute(z3.And(loop.guard, loop.transition, z3.Not(z3.Or(*choices))), "projected step")


def check_counts(p, pair, forced=None):
    """Try to disprove the online bound using an independent integer count encoding.

    Count translations either on the entire path or strictly after its last reset.
    No bounds, divisibility tests or guard reasoning from the online filter are used.
    """
    k = pair["gap"]
    a, b = dot(p.normal, pair["start"]), dot(p.normal, pair["end"])
    counts = [z3.FreshInt("uses") for d in p.increments]
    steps = sum(counts)
    shift = dot(p.increments, counts)
    no_reset = z3.And(steps == k, a+shift == b)
    if forced is not None:
        different = [n > 0 for d, n in zip(p.increments, counts) if d != forced]
        no_reset = z3.And(no_reset, z3.Or(*different))
    reset = [z3.And(steps < k, r+shift == b) for r in p.resets]
    _refute(z3.And(z3.Or(no_reset, *reset), *(n >= 0 for n in counts)), "endpoint constraint")


def audit_plan(loop, graph, forms, starts, ends, bound, limit, strategy, row, counts=None):
    counts = Counter() if counts is None else counts
    expected = plan(loop, graph, forms, starts, ends, bound, limit, retreat=strategy == "relation")
    if json.loads(row["relations"]) != json.loads(json.dumps(expected)):
        raise ValueError("changed relation schedule")
    if expected["pairs"] or expected["rejected"]:
        tests = {p.normal: p for p in projections(loop)}
        for p in tests.values():
            check_update(loop, p)
            counts["projection_checks"] += 1
        for pair in expected["rejected"]:
            check_counts(tests[pair["normal"]], pair)
            counts["exclusion_checks"] += 1
        for pair in expected["pairs"]:
            for i, slope in pair["slopes"]:
                unit = tuple(int(i == j) for j in range(len(loop.names)))
                check_counts(tests[unit], pair, slope)
                counts["slope_checks"] += 1
    return sorted({p["gap"] for p in expected["pairs"]})


def relation_metrics(groups, method, stats):
    entries = [(g, json.loads(g[method]["relations"])) for g in groups if g[method].get("relations")]
    original = [p for g, data in entries for p in data["rejected"] if not p["retreat"]]
    kept = [p for g, data in entries for p in data["pairs"] if not p["retreat"]]
    stats.update(
        candidate_pairs=len(original)+len(kept), rejected_pairs=len(original),
        reasons=dict(Counter(p["reason"] for p in original)),
        affected=sum(bool(data["rejected"]) for g, data in entries),
        extra_rejected=sum(p["retreat"] > 0 for g, data in entries for p in data["rejected"]),
        rescued=[g["key"] for g, data in entries if g[method]["via"] == "guided" and
                 any(p["retreat"] for p in data["pairs"])],
        fewer_depths=sum(len(json.loads(g[method]["predicted_gaps"])) <
                         len(json.loads(g["depth"]["predicted_gaps"] or "[]")) for g, data in entries),
        vs_depth_gains=[g["key"] for g in groups if g[method]["status"] == "VIOLATED" and
                        g["depth"]["status"] != "VIOLATED"],
        vs_depth_losses=[g["key"] for g in groups if g["depth"]["status"] == "VIOLATED" and
                         g[method]["status"] != "VIOLATED"])
