"""Exact streaming choice of training samples for a polynomial cell."""
from itertools import combinations_with_replacement
from math import gcd


def basis(points, n, products):
    """Keep a sample iff it increases the rank of the lifted observation matrix."""
    pivots = {}
    keep = []
    pairs = [(i, j) for i, j in combinations_with_replacement(range(n), 2) if products or i == j]
    for p in points:
        row = [1, *p[:n], *(p[i]*p[j] for i, j in pairs)]
        for i, value in enumerate(row):
            if not value:
                continue
            if i not in pivots:
                pivots[i] = row
                keep.append(p)
                break
            pivot = pivots[i]
            # Fraction-free elimination with content reduction bounds growth.
            tail = [pivot[i]*a-value*b for a, b in zip(row[i:], pivot[i:], strict=True)]
            divisor = gcd(*tail) or 1
            row[i:] = [v//divisor for v in tail]
    return keep
