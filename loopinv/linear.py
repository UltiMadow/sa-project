"""Fit bounded integer linear atoms jointly with ICE's existing predicate selectors."""

from __future__ import annotations

import math
from fractions import Fraction
from time import monotonic

import z3

from .adaptive import AdaptiveIceSearch
from .ice import Budget, Candidate, Counterexample, Disjunction, Predicate, SearchStopped
from .model import ExpressionParser, Loop
from .stages import LinearBudget

DEFAULT_BOUND = 32
DEFAULT_SLOTS = 2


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


def branch_arms(loop: Loop) -> tuple[Predicate, ...]:
    """For each branch comparison g, use ¬g as the other arm of g ⇒ relation."""
    if loop.syntax is None:
        return ()
    parser = ExpressionParser(loop.names)
    arms = {}
    start = 1 + int(loop.explicit_exit is not None)
    for condition in loop.syntax.conditions[start:]:
        for expr, op in parser.comparisons(condition):
            if any(expr.coefficients):
                atom = Predicate(expr.coefficients, -expr.constant, op != "<=", op != "!=")
                arms[atom] = None
    return tuple(arms)


class LinearAtom:
    """A concrete ICE point makes a·x linear in the unknown coefficients a."""

    def __init__(self, index: int, width: int, arms: tuple[Predicate, ...]):
        prefix = f"fit_{index}"
        self.a = tuple(z3.Int(f"{prefix}_a{i}") for i in range(width))
        self.b = z3.Int(f"{prefix}_b")
        self.equality = z3.Bool(f"{prefix}_eq")
        self.arm = z3.Int(f"{prefix}_arm")
        self.arms = arms

    def constrain(self, solver: z3.Optimize, bound: int) -> None:
        for value in (*self.a, self.b):
            solver.add(value >= -bound, value <= bound)
        solver.add(z3.Or(*(a != 0 for a in self.a)))
        solver.add(self.arm >= 0, self.arm <= len(self.arms))

    def accept(self, point: tuple[int, ...]) -> z3.BoolRef:
        lhs = z3.Sum([a * x for a, x in zip(self.a, point) if x])
        relation = z3.If(self.equality, lhs == self.b, lhs <= self.b)
        skipped = [self.arm == i for i, p in enumerate(self.arms, 1) if p.holds(point)]
        return z3.Or(relation, *skipped) if skipped else relation

    def decode(self, model: z3.ModelRef) -> Candidate:
        atom = Predicate(tuple(model.eval(a).as_long() for a in self.a),
                         model.eval(self.b).as_long(), z3.is_true(model.eval(self.equality)))
        arm = model.eval(self.arm).as_long()
        return Disjunction(self.arms[arm - 1], atom) if arm else atom


class LinearIceSearch(AdaptiveIceSearch):
    """Exhaust the original adaptive search before enlarging the hypothesis space."""

    def __init__(self, pool: list[Candidate], entry: tuple[Predicate, ...],
                 exit_atoms: tuple[Predicate, ...], max_disjunctions: int, loop: Loop,
                 max_linear: int, coefficient_bound: int):
        super().__init__(pool, entry, exit_atoms, max_disjunctions)
        self.loop = loop
        self.max_linear = max_linear
        self.bound = coefficient_bound
        self.atoms: list[LinearAtom] = []
        self.started: float | None = None
        self.initial_queries = 0
        self.initial_expansions = 0
        self.fitted: tuple[Candidate, ...] = ()
        self.linear_rounds = 0
        self.by_branch = False
        self.arms: tuple[Predicate, ...] = ()
        self.free_directions: list[tuple[int, ...]] = []

    def check_short_traces(self, budget: Budget) -> None:
        """Add a conflicting ICE chain if an error is reachable in at most two steps."""
        loop = self.loop
        states = [loop.state]
        solver = z3.Solver()
        solver.add(loop.precondition)
        for depth in range(3):
            solver.push()
            bad = z3.And(loop.exit_condition, z3.Not(loop.postcondition))
            solver.add(z3.substitute(bad, *zip(loop.state, states[-1])))
            if budget.check(solver, "generation") == z3.sat:
                model = solver.model()
                points = [tuple(model.eval(x, model_completion=True).as_long() for x in state)
                          for state in states]
                self.history.append(Counterexample("initialization", points[0]))
                for before, after in zip(points, points[1:]):
                    self.history.append(Counterexample("preservation", before, after))
                self.history.append(Counterexample("exit", points[-1]))
                raise SearchStopped("conflicting ICE examples on a short trace")
            solver.pop()
            if depth < 2:
                after = tuple(z3.FreshInt("trace") for _ in loop.names)
                solver.add(z3.substitute(z3.And(loop.guard, loop.transition),
                                         *zip(loop.state + loop.next_state, states[-1] + after)))
                states.append(after)

    def grow(self, budget: Budget) -> bool:
        if not self.max_linear or (self.started is None and len(self.clauses) < min(self.available, self.limit)):
            return super().grow(budget)
        budget.remaining_ms()
        if self.started is None:
            self.started = monotonic()
            if isinstance(budget, LinearBudget):
                budget.begin(self.started)
            self.initial_queries = sum(budget.queries.values())
            self.initial_expansions = len(self.clauses)
            self.check_short_traces(budget)
            self.arms = branch_arms(self.loop) if self.limit else ()
            if self.loop.syntax:
                parser = ExpressionParser(self.loop.names)
                rows = [expr.coefficients for expr, _ in parser.comparisons(self.loop.syntax.entry)]
                self.free_directions = nullspace(rows, len(self.loop.names))
            # Reuse the samples, not the previous choice of disjunctions.
            self.clauses.clear()
            # First try a separate equation for each branch test. A single global
            # separator can otherwise keep chasing successively larger examples.
            if 0 < len(self.arms) <= min(self.max_linear, self.limit):
                self.by_branch = True
                self.atoms = [LinearAtom(i, len(self.loop.names), (arm,))
                              for i, arm in enumerate(self.arms)]
                self.rebuild(budget)
                return True
        if self.by_branch:
            self.by_branch = False
            self.atoms.clear()
        if len(self.atoms) < self.max_linear:
            self.atoms.append(LinearAtom(len(self.atoms), len(self.loop.names), self.arms))
            self.rebuild(budget)
        elif len(self.clauses) < min(self.available, self.limit):
            # A mixed proof may also require ordinary entry/exit disjunctions.
            self.expand(budget)
        else:
            raise SearchStopped("bounded linear candidate space exhausted")
        return True

    def constrain(self) -> None:
        super().constrain()
        if not self.atoms:
            return
        for atom in self.atoms:
            atom.constrain(self.optimizer, self.bound)
            if self.by_branch:
                self.optimizer.add(atom.arm == 1, atom.equality)
            # Entry is invariant under every shift t*d along its nullspace.
            # An unconditional halfspace accepting all entries must have a·d = 0.
            for direction in self.free_directions:
                product = z3.Sum([a * d for a, d in zip(atom.a, direction) if d])
                self.optimizer.add(z3.Implies(atom.arm == 0, product == 0))
        gated = z3.Sum([z3.If(atom.arm != 0, 1, 0) for atom in self.atoms])
        self.optimizer.add(gated + len(self.clauses) <= self.limit)
        self.optimizer.minimize(z3.Sum([z3.Abs(v) for atom in self.atoms
                                        for v in (*atom.a, atom.b)]) + gated)

    def accept(self, state: tuple[int, ...]) -> z3.BoolRef:
        previous = super().accept(state)
        if not self.atoms:
            return previous
        return z3.And(previous, *(atom.accept(state) for atom in self.atoms))

    def decode(self, model: z3.ModelRef) -> tuple[Candidate, ...]:
        current = super().decode(model)
        if not self.atoms:
            return current
        self.linear_rounds += 1
        self.fitted = tuple(atom.decode(model) for atom in self.atoms)
        return tuple(dict.fromkeys(current + self.fitted))

    def linear_statistics(self, budget: Budget) -> dict:
        active = self.started is not None
        return {
            "linear_slots": len(self.atoms),
            "linear_rounds": self.linear_rounds,
            "linear_queries": sum(budget.queries.values()) - self.initial_queries if active else 0,
            "linear_ms": round((monotonic() - self.started) * 1000, 3) if active else 0,
            "prior_expansions": self.initial_expansions if active else len(self.clauses),
        }
