"""Exact linear algebra shared by predicate generation and template selection."""

import math
from fractions import Fraction


def nullspace(rows: list[tuple[int, ...]], width: int) -> list[tuple[int, ...]]:
    """Integer-scaled basis for the rational nullspace of the supplied rows."""
    matrix = [[Fraction(value) for value in row] for row in rows if any(row)]
    pivots = []
    for column in range(width):
        rank = len(pivots)
        pivot = next((index for index in range(rank, len(matrix)) if matrix[index][column]), None)
        if pivot is None:
            continue
        matrix[rank], matrix[pivot] = matrix[pivot], matrix[rank]
        leading = matrix[rank][column]
        matrix[rank] = [value / leading for value in matrix[rank]]
        for index, row in enumerate(matrix):
            if index != rank and row[column]:
                matrix[index] = [a - row[column] * b for a, b in zip(row, matrix[rank])]
        pivots.append(column)

    basis = []
    for free in range(width):
        if free in pivots:
            continue
        vector = [Fraction(0)] * width
        vector[free] = Fraction(1)
        for index, pivot in enumerate(pivots):
            vector[pivot] = -matrix[index][free]
        multiplier = math.lcm(*(value.denominator for value in vector))
        integral = tuple(int(multiplier * value) for value in vector)
        if next(value for value in integral if value) < 0:
            integral = tuple(-value for value in integral)
        basis.append(integral)
    return basis
