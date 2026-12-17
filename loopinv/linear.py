"""Fit bounded integer linear atoms jointly with ICE's existing predicate selectors."""

from __future__ import annotations

from time import monotonic

import z3

from .adaptive import AdaptiveIceSearch
from .affine import AffineGuide
from .algebra import nullspace
from .bmc import Unrolling
from .ice import Budget, Candidate, Counterexample, Disjunction, Predicate, SearchStopped
from .layers import extension
from .model import ExpressionParser, Loop
from .modular import ModularGuide
from .phase import PhaseGuide
from .phase_equalities import PhaseEqualities
from .routing import StageRouter
from .stages import LinearBudget
from .templates import Evidence, TemplateGuide, branch_origins, term
from .trace import TraceFound

DEFAULT_BOUND = 32
DEFAULT_SLOTS = 2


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

    def constrain(self, solver: z3.Optimize, bound: int, origin=None) -> None:
        for value in self.a:
            solver.add(value >= -bound, value <= bound)
        if origin is None:
            solver.add(self.b >= -bound, self.b <= bound)
        else:
            solver.add(z3.Or(z3.And(self.b >= -bound, self.b <= bound),
                             z3.And(self.arm == 1, self.equality, self.b == term(self.a, origin))))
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
    """Grow the candidate language, optionally routing via concrete ICE evidence."""

    def __init__(self, pool: list[Candidate], entry: tuple[Predicate, ...],
                 exit_atoms: tuple[Predicate, ...], max_disjunctions: int, loop: Loop,
                 max_linear: int, coefficient_bound: int, guide: TemplateGuide | None = None,
                 router: StageRouter | None = None, modular: ModularGuide | None = None,
                 affine: AffineGuide | None = None, phase_equalities: bool = False, *,
                 budget: Budget | None = None, layered: bool = False, partial_atoms: bool = False):
        super().__init__(pool, entry, exit_atoms, max_disjunctions, budget=budget)
        self.loop = loop
        self.layered = layered
        self.partial_atoms = partial_atoms
        self.added_pairs = 0
        self.max_linear = max_linear
        self.bound = coefficient_bound
        self.guide = guide
        self.router = router
        self.affine = affine
        self.regional = PhaseEqualities() if phase_equalities and self.limit else None
        self.modular = modular
        self.phase = PhaseGuide() if modular and modular.mode == "gcd-phase" and self.limit else None
        self.phase_choices: list[z3.BoolRef] = []
        if self.phase:
            self.modular.stats["phase"] = self.phase.stats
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
        points = Unrolling(self.loop).search(2, budget, "generation")
        if points is not None:
            self.history.append(Counterexample("initialization", points[0]))
            for before, after in zip(points, points[1:]):
                self.history.append(Counterexample("preservation", before, after))
            self.history.append(Counterexample("exit", points[-1]))
            raise TraceFound(points, "short-trace")

    def select(self, budget: Budget) -> tuple[Candidate, ...] | None:
        if self.regional and self.regional.active:
            return super().select(budget)
        if self.affine and self.started is None:
            candidate = self.affine.probe(self, budget)
            if candidate is not None:
                return candidate
        if self.router and self.started is None:
            candidate = self.router.probe(self, budget)
            if candidate is not None:
                return candidate
        return super().select(budget)

    def grow(self, budget: Budget) -> bool:
        if self.layered:
            extra = extension(self.loop, self.pool, self.history, budget)
            if extra:
                first = len(self.pool)
                self.pool.extend(extra)
                self.choices.extend(z3.Bool(f"select_{i}") for i in range(first, len(self.pool)))
                self.added_pairs += len(extra)
                self.rebuild(budget)
                return True
            # Move on to the existing modular, disjunctive and fitting stages.
            self.layered = False
        added = []
        if self.modular and not self.modular.tried:
            added = self.modular.discover(self, budget)
        if self.regional and not self.regional.stats["start"]:
            self.regional.prepare(self, branch_arms(self.loop), added, budget)
            if not added and self.regional.active:
                return True
        # Only try conditional atoms when the global pool cannot fit the history.
        if not added and self.phase and not self.phase.tried:
            added = self.phase.discover(self, branch_arms(self.loop), budget)
        if added:
            start = len(self.pool)
            self.pool.extend(added)
            self.choices.extend(z3.Bool(f"select_{i}") for i in range(start, len(self.pool)))
            if self.phase and self.phase.tried:
                self.phase_choices = self.choices[start:]
            self.rebuild(budget)
            return True
        if not self.max_linear:
            return super().grow(budget)
        if self.started is None and len(self.clauses) < min(self.available, self.limit):
            if not self.router or not self.router.skip_remaining(self, budget):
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
            # A fallback True is not the entry set. Its apparent translation
            # invariance would force every unconditional coefficient to zero.
            if self.loop.syntax and (not self.partial_atoms or self.loop.syntax.entry_exact):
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

    def select_once(self, budget: Budget) -> tuple[Candidate, ...] | None:
        if self.regional and self.regional.active:
            candidate = self.regional.probe(self, budget)
            if candidate is not None:
                return candidate
        if self.guide and self.atoms:
            candidate = self.guide.try_fit(self, budget)
            if candidate is not None:
                return candidate
        return super().select_once(budget)

    def constrain(self) -> None:
        super().constrain()
        used = len(self.clauses)
        if self.phase_choices:
            used += z3.Sum([z3.If(choice, 1, 0) for choice in self.phase_choices])
            if not self.atoms:
                self.optimizer.add(used <= self.limit)
        if not self.atoms:
            return
        origins = [None] * len(self.atoms)
        if self.guide and self.guide.derived_offsets and self.by_branch:
            origins = branch_origins(Evidence.collect(self.history), self.arms)
            self.guide.offsets = sum(p is not None for p in origins)
        for atom, origin in zip(self.atoms, origins):
            atom.constrain(self.optimizer, self.bound, origin)
            if self.by_branch:
                self.optimizer.add(atom.arm == 1, atom.equality)
            # Entry is invariant under every shift t*d along its nullspace.
            # An unconditional halfspace accepting all entries must have a·d = 0.
            for direction in self.free_directions:
                product = z3.Sum([a * d for a, d in zip(atom.a, direction) if d])
                self.optimizer.add(z3.Implies(atom.arm == 0, product == 0))
        gated = z3.Sum([z3.If(atom.arm != 0, 1, 0) for atom in self.atoms])
        self.optimizer.add(gated + used <= self.limit)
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
        start = budget.linear_start if isinstance(budget, LinearBudget) else self.started
        return {
            **(self.guide.statistics() if self.guide else {}),
            **({"routing": self.router.statistics()} if self.router else {}),
            **({"modular": self.modular.stats} if self.modular else {}),
            **({"affine": self.affine.stats} if self.affine else {}),
            **({"phase_equalities": self.regional.stats} if self.regional else {}),
            "linear_slots": len(self.atoms),
            "linear_rounds": self.linear_rounds,
            "linear_queries": sum(budget.queries.values()) - self.initial_queries if active else 0,
            "linear_ms": round((monotonic() - start) * 1000, 3) if active else 0,
            "prior_expansions": self.initial_expansions if active else len(self.clauses),
        }
