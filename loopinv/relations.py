"""Necessary endpoint relations for a known number of guarded affine steps."""

from __future__ import annotations

from dataclasses import dataclass
from itertools import combinations, product
from math import gcd

from .algebra import nullspace
from .depth import fixed_coordinates, predict_gaps
from .ice import dot


@dataclass(frozen=True)
class Projection:
    """All branches either add a constant to c·x or set c·x to a constant."""

    normal: tuple[int, ...]
    increments: tuple[int, ...]
    resets: tuple[int, ...]

    def check(self, start, end, k):
        """Return an exclusion reason, or an optional step forced on every path."""
        a, b = dot(self.normal, start), dot(self.normal, end)
        if k == 0:
            return ("identity" if a != b else None), None
        ds = self.increments
        if not ds:
            return ("reset" if b not in self.resets else None), None
        lower, upper = ds[0], ds[-1]
        # If a reset occurs, the final reset is followed by 0..k-1 additions.
        # Relax their exact count. A possible reset prevents using an extremal slope.
        modulus = gcd(*ds)
        for r in self.resets:
            if (min(lower, 0)*(k-1) <= b-r <= max(upper, 0)*(k-1)
                    and (not modulus or (b-r) % modulus == 0)):
                return None, None
        change = b-a
        if not k*lower <= change <= k*upper:
            return "range", None
        stride = gcd(*(d-lower for d in ds))
        if stride and (change-k*lower) % stride:
            return "residue", None
        # Attaining the sum of k upper (lower) bounds requires equality at every step.
        if change in (k*lower, k*upper):
            return None, change // k
        return None, None


def projections(loop):
    """Project all updates, dropping any direction unsupported by even one branch."""
    updates = loop.syntax.updates if loop.syntax else ()
    if not updates:
        return ()
    n = len(loop.names)
    units = [tuple(int(i == j) for i in range(n)) for j in range(n)]
    normals = dict.fromkeys(units)
    for i, j in combinations(range(n), 2):
        for sign in (1, -1):
            normals[tuple(a+sign*b for a, b in zip(units[i], units[j]))] = None
    rows = set()
    for update in updates:
        rows.add(tuple(v.constant for v in update))
        for j in range(n):
            rows.add(tuple(v.coefficients[j]-int(i == j) for i, v in enumerate(update)))
    # Also recover invariant linear forms with more than two variables.
    normals.update(dict.fromkeys(nullspace(sorted(rows), n)))
    out = []
    for c in normals:
        increments, resets = set(), set()
        for update in updates:
            linear = tuple(sum(w*v.coefficients[j] for w, v in zip(c, update)) for j in range(n))
            offset = sum(w*v.constant for w, v in zip(c, update))
            if linear == c:
                increments.add(offset)
            elif not any(linear):
                resets.add(offset)
            else:
                break
        else:
            out.append(Projection(c, tuple(sorted(increments)), tuple(sorted(resets))))
    return tuple(out)


def plan(loop, graph, forms, starts, ends, bound, limit, *, retreat):
    """Filter whole pairs, optionally trying nearby ancestors when all leaves fail."""
    tests = projections(loop) if forms and starts and ends else ()
    pending = list(product(starts, ends))
    seen = set(pending)
    accepted, rejected = [], []
    level = 0
    extra = limit * limit
    while forms and pending:
        following = []
        for s, t in pending:
            gaps = predict_gaps(forms, graph, [s], [t], bound)
            if not gaps:
                continue
            k = gaps[0]
            pair = dict(start=s, end=t, gap=k, retreat=level)
            slopes = []
            for test in tests:
                reason, slope = test.check(s, t, k)
                if reason:
                    rejected.append(dict(**pair, reason=reason, normal=test.normal))
                    break
                if (slope is not None and sum(map(abs, test.normal)) == 1
                        and 1 in test.normal and (test.resets or len(test.increments) > 1)):
                    slopes.append((test.normal.index(1), slope))
            else:
                accepted.append(dict(**pair, slopes=slopes))
                continue
            if retreat and extra:
                for p in ((graph.parent[s], t), (s, graph.following[t])):
                    if extra and None not in p and p not in seen:
                        following.append(p)
                        seen.add(p)
                        extra -= 1
        if accepted:
            break
        pending = following
        level += 1
    return dict(pairs=accepted, rejected=rejected)


def pair_coordinates(loop, pairs, *, tighten):
    """Instantiate a coordinate only if all pairs agree on its start and slope."""
    fixed = fixed_coordinates(loop, [p["start"] for p in pairs])
    if tighten:
        common = None
        for p in pairs:
            here = {(i, p["start"][i], d) for i, d in p["slopes"]}
            common = here if common is None else common & here
        for i, value, step in common or ():
            fixed[i] = (value, step)
    return fixed
