"""Exact gap lengths for concrete ICE endpoints under common affine progress."""

from __future__ import annotations

from .algebra import nullspace
from .ice import dot
from .model import Loop

DEPTH_MODES = ("depth-symbolic", "depth")
RELATION_MODES = ("relation-prune", "relation")
SCHEDULED_MODES = DEPTH_MODES + RELATION_MODES


def progress_forms(loop: Loop) -> tuple[tuple[tuple[int, ...], int], ...]:
    """Find c with c·x' = c·x + d, d != 0, for every affine update.

    For x' = A_j x + b_j, c annihilates each column of A_j - I and
    every b_j - b_0. This is independent of which guards are enabled.
    """
    updates = loop.syntax.updates if loop.syntax else ()
    if not updates:
        return ()
    n = len(loop.names)
    base = tuple(v.constant for v in updates[0])
    rows = set()
    for branch in updates:
        rows.add(tuple(v.constant - b for v, b in zip(branch, base, strict=True)))
        for j in range(n):
            rows.add(tuple(v.coefficients[j] - int(i == j) for i, v in enumerate(branch)))
    return tuple((c, d) for c in nullspace(sorted(rows), n) if (d := dot(c, base)))


def predict_gaps(forms, graph, starts, ends, max_depth):
    """Union over endpoint pairs, intersection over progress equations for one pair."""
    if not forms:
        return []
    gaps = set()
    for start in starts:
        for end in ends:
            diff = tuple(t - s for s, t in zip(start, end, strict=True))
            c, d = forms[0]
            k, r = divmod(dot(c, diff), d)
            if r or k < 0 or graph.forward[start] + k + graph.backward[end] > max_depth:
                continue
            if all(dot(w, diff) == k * step for w, step in forms[1:]):
                gaps.add(k)
    return sorted(gaps)


def fixed_coordinates(loop, starts):
    """An anchored coordinate x' = x + d can be instantiated at every frame."""
    updates = loop.syntax.updates if loop.syntax else ()
    fixed = {}
    if updates and starts:
        for i, term in enumerate(updates[0]):
            unit = tuple(int(i == j) for j in range(len(loop.names)))
            if (term.coefficients == unit and all(row[i] == term for row in updates)
                    and all(p[i] == starts[0][i] for p in starts)):
                fixed[i] = (starts[0][i], term.constant)
    return fixed
