"""Replay concrete ICE examples when adding symbolic entry/exit disjunctions."""

from __future__ import annotations

from collections import Counter, defaultdict

import z3

from .ice import Budget, Candidate, Counterexample, Disjunction, IceSearch, Predicate, SearchStopped


class SymbolicClause:
    """Choose one entry atom and one exit atom without constructing their product."""

    def __init__(self, index: int, entry: tuple[Predicate, ...], exit_atoms: tuple[Predicate, ...]):
        self.left = {atom: z3.Bool(f"entry_{index}_{i}") for i, atom in enumerate(entry)}
        self.right = {atom: z3.Bool(f"exit_{index}_{i}") for i, atom in enumerate(exit_atoms)}

    def constrain(self, solver: z3.Optimize) -> None:
        for side in (self.left, self.right):
            solver.add(z3.PbEq([(choice, 1) for choice in side.values()], 1))

        # For atoms present on both sides keep only the strictly increasing orientation.
        # A prefix avoids enumerating all pairs of shared atoms.
        earlier = z3.BoolVal(False)
        for atom in sorted(self.left.keys() & self.right.keys()):
            earlier = z3.Or(earlier, self.right[atom])
            solver.add(z3.Implies(self.left[atom], z3.Not(earlier)))

    def accept(self, state: tuple[int, ...]) -> z3.BoolRef:
        return z3.Or(*(choice for side in (self.left, self.right)
                       for atom, choice in side.items() if atom.holds(state)))

    def decode(self, model: z3.ModelRef) -> Disjunction:
        selected = [atom for side in (self.left, self.right)
                    for atom, choice in side.items() if z3.is_true(model.eval(choice))]
        return Disjunction(*sorted(selected))


class AdaptiveIceSearch(IceSearch):
    """Start with conjunctions. Grow only after UNSAT under all recorded examples."""

    def __init__(self, pool: list[Candidate], entry: tuple[Predicate, ...],
                 exit_atoms: tuple[Predicate, ...], max_disjunctions: int):
        super().__init__(pool)
        self.entry = entry
        self.exit_atoms = exit_atoms
        self.limit = max_disjunctions
        shared = len(set(entry).intersection(exit_atoms))
        # Remove identical arms and reversed duplicates, as in the static M2 pool.
        self.available = len(entry) * len(exit_atoms) - shared * (shared + 1) // 2
        self.history: list[Counterexample] = []
        self.clauses: list[SymbolicClause] = []
        self.replayed = 0

    def refine(self, example: Counterexample) -> None:
        self.history.append(example)
        super().refine(example)

    def accept(self, state: tuple[int, ...]) -> z3.BoolRef:
        atoms = super().accept(state)
        if not self.clauses:
            return atoms
        return z3.And(atoms, *(clause.accept(state) for clause in self.clauses))

    def decode(self, model: z3.ModelRef) -> tuple[Candidate, ...]:
        return super().decode(model) + tuple(clause.decode(model) for clause in self.clauses)

    def conflicting_examples(self) -> bool:
        """A positive leading to a negative via observed steps rules out any classifier."""
        successors = defaultdict(list)
        positive = set()
        negative = set()
        for example in self.history:
            if example.phase == "initialization":
                positive.add(example.state)
            elif example.next_state is not None:
                successors[example.state].append(example.next_state)
            else:
                negative.add(example.state)

        pending = list(positive)
        while pending:
            state = pending.pop()
            if state in negative:
                return True
            for after in successors.get(state, ()):
                if after not in positive:
                    positive.add(after)
                    pending.append(after)
        return False

    def select_once(self, budget: Budget) -> tuple[Candidate, ...] | None:
        return super().select(budget)

    def select(self, budget: Budget) -> tuple[Candidate, ...] | None:
        while True:
            candidate = self.select_once(budget)
            if candidate is not None:
                return candidate
            if self.conflicting_examples():
                raise SearchStopped("conflicting ICE examples")
            if not self.grow(budget):
                return None

    def grow(self, budget: Budget) -> bool:
        if len(self.clauses) == self.available:
            return False
        if len(self.clauses) >= self.limit:
            raise SearchStopped("adaptive disjunction limit reached")
        self.expand(budget)
        return True

    def expand(self, budget: Budget) -> None:
        budget.remaining_ms()
        self.clauses.append(SymbolicClause(len(self.clauses), self.entry, self.exit_atoms))
        self.rebuild(budget)

    def rebuild(self, budget: Budget) -> None:
        # The old acceptance formulas only describe the previous search space.
        # Re-encode all examples under the new language, without recording them twice.
        self.reset_optimizer()
        self.constrain()
        for example in self.history:
            budget.remaining_ms()
            super().refine(example)
            self.replayed += 1

    def constrain(self) -> None:
        for clause in self.clauses:
            clause.constrain(self.optimizer)

    def statistics(self) -> dict[str, int]:
        counts = Counter(example.phase for example in self.history)
        return {
            "expansions": len(self.clauses),
            "selectors": len(self.clauses) * (len(self.entry) + len(self.exit_atoms)),
            "replayed_examples": self.replayed,
            "positive": counts["initialization"],
            "negative": counts["exit"],
            "implications": counts["preservation"],
        }
