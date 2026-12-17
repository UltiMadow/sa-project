"""Explore counterexample consistency offline. None of these tests returns a proof."""

from itertools import combinations, product

import z3


def points(examples):
    index = {}
    pos = neg = 0
    edges = []

    def bit(state):
        return 1 << index.setdefault(tuple(state), len(index))

    for phase, a, b in examples:
        if phase == "initialization":
            pos |= bit(a)
        elif phase == "exit":
            neg |= bit(a)
        elif phase == "preservation":
            edges.append((bit(a), bit(b)))
        else:
            raise ValueError(phase)
    return list(index), pos, neg, edges


def consistent(samples, columns):
    """Transpose ICE: a column marks the points rejected by one atom.

    Retain all columns that accept required points. If no surviving column
    rejects an implication source, force the target and iterate to closure.
    """
    _, required, negative, edges = samples
    while True:
        excluded = 0
        for rejected in columns:
            if not required & rejected:
                excluded |= rejected
        if negative & ~excluded:
            return False
        before = required
        for a, b in edges:
            if not excluded & a:
                required |= b
        if before == required:
            return True


def directions(states, axes, constants=None):
    """Represent every distinguishable threshold, collapsing duplicates."""
    masks = set()
    for axis in axes:
        values = [sum(p[i]*c for i, c in axis) for p in states]
        if constants is None:
            # A cut below the minimum rejects everything.
            limits = [min(values)-1, *set(values)]
        else:
            limits = constants
        for c in limits:
            masks.add(sum(1 << j for j, v in enumerate(values) if v > c))
    return masks - {0}


def crossed(left, right):
    return {x & y for x in left for y in right if x & y}


def hull_contains(states, accepted, i):
    """Rational convex hull at a fixed Boolean valuation."""
    if not accepted:
        return False
    if len(accepted) == 1:
        return states[accepted[0]] == states[i]
    weights = [z3.Real(f"w_{j}") for j in accepted]
    solver = z3.Solver()
    solver.set(timeout=3000)
    solver.add(z3.Sum(weights) == 1, *(w >= 0 for w in weights))
    for k, value in enumerate(states[i]):
        solver.add(z3.Sum([w * states[j][k] for w, j in zip(weights, accepted)]) == value)
    status = solver.check()
    if status == z3.unknown:
        raise ValueError("convex hull check inconclusive")
    return status == z3.sat


def convex(samples, bits):
    """Closure for arbitrary linear conjunctions per complete Boolean assignment."""
    states, required, negative, edges = samples
    groups = [tuple(p[i] for i in bits) for p in states]
    tested = {}
    while True:
        before = required

        def must(bit):
            if required & bit:
                return True
            i = bit.bit_length()-1
            accepted = tuple(j for j, g in enumerate(groups) if g == groups[i] and required >> j & 1)
            if (i, accepted) not in tested:
                tested[i, accepted] = hull_contains(states, accepted, i)
            return tested[i, accepted]

        for a, b in edges:
            if not b & required and must(a):
                required |= b
        for i in range(len(states)):
            if negative >> i & 1 and must(1 << i):
                return False
        if before == required:
            return True


def expand(bank):
    samples = points(bank["examples"])
    states = samples[0]
    bits = bank["bits"]
    if any(p[i] not in (0, 1) for p in states for i in bits):
        raise ValueError("non-Boolean observation")
    guards = {sum(1 << j for j, p in enumerate(states) if p[b] == v)
              for b in bank["guards"] for v in (0, 1)}
    if set(bits) != set(bank["guards"]):
        raise ValueError("expected all Boolean guards")
    linear = directions(states, bank["axes"], bank["constants"])
    original = guards | linear | crossed(guards, linear)
    if consistent(samples, original):
        raise ValueError("disagreement with the frozen solver on a mask conflict")
    pairs = crossed(guards, guards)
    unlimited = directions(states, bank["axes"])
    slots = sorted(set(range(len(states[0])))-set(bits))
    axes = (tuple(zip(idx, signs)) for idx in combinations(slots, 3) for signs in product((1, -1), repeat=3))
    triples = directions(states, axes, bank["constants"])
    # Each row changes exactly one syntactic feature of the finite bank.
    extras = dict(bool_pairs=pairs, two_guards=crossed(pairs, linear),
                  thresholds=unlimited | crossed(guards, unlimited),
                  triples=triples | crossed(guards, triples),
                  arithmetic_or=crossed(linear, linear))
    results = {k: consistent(samples, original | v) for k, v in extras.items()}
    results["convex"] = convex(samples, bits)
    if not results["convex"] and any(results[k] for k in extras if k != "arithmetic_or"):
        raise ValueError("unexpected convex separator")
    return results
