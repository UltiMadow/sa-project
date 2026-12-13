"""ICE-DT-penalty, a reimplementation of Garg et al., POPL 2016, Alg. 2.

Use primitive and octagonal attributes with learned integer thresholds. This
learner gets no templates, syntax atoms, or answers from our other modes.
"""

from __future__ import annotations

import math
from collections import defaultdict
from dataclasses import dataclass
from itertools import combinations, count
from time import monotonic

import z3

from .ice import Budget, Counterexample, Predicate, SearchStopped, dot
from .model import Loop
from .spacer_benchmark import Run
from .synthesis import state_values

State = tuple[int, ...]
Edge = tuple[State, State]


def attributes(width: int) -> tuple[State, ...]:
    # Opposite signs give the same binary partitions with children exchanged.
    units = [tuple(int(i == j) for j in range(width)) for i in range(width)]
    pairs = [tuple(a + sign * b for a, b in zip(x, y))
             for x, y in combinations(units, 2) for sign in (1, -1)]
    return tuple(units + pairs)


def mass(p: int, n: int) -> float:
    """(p+n) times binary entropy on the labeled points."""
    if not p or not n:
        return 0.0
    return p * math.log2((p + n) / p) + n * math.log2((p + n) / n)


def cut_cost(pos: int, neg: int, lp: int, ln: int, lr: int, rl: int) -> float:
    """Weighted child entropy plus the directed implication penalty (Eq. 1)."""
    rp, rn = pos - lp, neg - ln
    pairs = (lp + ln) * (rp + rn)
    # If a side has no labeled examples there is no evidence a cut is safe.
    discount = (lr * ln * rp + rl * rn * lp) / pairs if pairs else 0.0
    return (mass(lp, ln) + mass(rp, rn)) / (pos + neg) + lr + rl - discount


@dataclass(frozen=True)
class Node:
    test: Predicate
    left: Node | bool
    right: Node | bool


def encode(tree: Node | bool, variables: tuple) -> z3.BoolRef:
    if isinstance(tree, bool):
        return z3.BoolVal(tree)
    return z3.If(tree.test.encode(variables), encode(tree.left, variables),
                 encode(tree.right, variables))


def display(tree: Node | bool, names: tuple[str, ...]) -> str:
    if isinstance(tree, bool):
        return str(tree)
    test = tree.test.display(names)
    left, right = display(tree.left, names), display(tree.right, names)
    if tree.left is True and tree.right is False:
        return test
    if tree.left is False and tree.right is True:
        return f"not ({test})"
    return f"((({test}) and ({left})) or (not ({test}) and ({right})))"


class Learner:
    """Rebuild a consistent tree, sharing inferred labels across sibling nodes."""

    def __init__(self, width: int, examples: list[Counterexample], budget: Budget):
        self.budget = budget
        self.attributes = attributes(width)
        self.labels: dict[State, bool] = {}
        self.forward = defaultdict(set)
        self.backward = defaultdict(set)
        self.edges: set[Edge] = set()
        points = set()
        for ex in examples:
            points.add(ex.state)
            if ex.next_state is not None:
                points.add(ex.next_state)
                self.edges.add((ex.state, ex.next_state))
                self.forward[ex.state].add(ex.next_state)
                self.backward[ex.next_state].add(ex.state)
        self.points = sorted(points)
        for ex in examples:
            if ex.next_state is None:
                self.assign(ex.state, ex.phase == "initialization")

    def assign(self, point: State, value: bool) -> None:
        pending = [point]
        graph = self.forward if value else self.backward
        while pending:
            current = pending.pop()
            if current in self.labels:
                if self.labels[current] != value:
                    raise SearchStopped("inconsistent ICE sample")
                continue
            self.labels[current] = value
            pending.extend(graph.get(current, ()))

    def split(self, points: list[State], pos: int, neg: int) -> Predicate:
        inside = set(points)
        edges = [(x, y) for x, y in self.edges if x in inside and y in inside]
        best, answer = math.inf, None
        for direction in self.attributes:
            self.budget.remaining_ms()
            values = {p: dot(direction, p) for p in points}
            groups = defaultdict(list)
            for p, v in values.items():
                groups[v].append(p)
            # An edge crosses every threshold from the smaller endpoint
            # (inclusive) to the larger one (exclusive). Sweep each column once.
            forward, backward = defaultdict(int), defaultdict(int)
            for x, y in edges:
                a, b = values[x], values[y]
                delta = forward if a < b else backward
                delta[min(a, b)] += 1
                delta[max(a, b)] -= 1
            lp = ln = lr = rl = 0
            for threshold in sorted(groups)[:-1]:
                for point in groups[threshold]:
                    label = self.labels.get(point)
                    lp += label is True
                    ln += label is False
                lr += forward[threshold]
                rl += backward[threshold]
                cost = cut_cost(pos, neg, lp, ln, lr, rl)
                if cost < best:
                    best, answer = cost, Predicate(direction, threshold)
        if answer is None:
            raise ValueError("distinct labels cannot be separated by primitive attributes")
        return answer

    def learn(self, points: list[State] | None = None) -> Node | bool:
        self.budget.remaining_ms()
        if points is None:
            points = self.points
        pos = sum(self.labels.get(x) is True for x in points)
        neg = sum(self.labels.get(x) is False for x in points)
        if not neg or not pos:
            value = not neg
            for x in points:
                self.assign(x, value)
            return value
        split = self.split(points, pos, neg)
        left, right = [], []
        for x in points:
            (left if split.holds(x) else right).append(x)
        first = self.learn(left)
        return Node(split, first, self.learn(right))


def teach(loop: Loop, tree: Node | bool, budget: Budget) -> Counterexample | None:
    now, after = encode(tree, loop.state), encode(tree, loop.next_state)
    checks = (
        ("initialization", z3.And(loop.precondition, z3.Not(now))),
        ("exit", z3.And(now, loop.exit_condition, z3.Not(loop.postcondition))),
        ("preservation", z3.And(now, loop.guard, loop.transition, z3.Not(after))),
    )
    for phase, formula in checks:
        solver = z3.Solver()
        solver.add(formula)
        variables = loop.state + (loop.next_state if phase == "preservation" else ())
        # The last query is unrestricted. Small examples only bias learning.
        for limit in (2, 5, 10, None):
            if limit is not None:
                solver.push()
                solver.add(*(z3.And(-limit <= v, v <= limit) for v in variables))
            if budget.check(solver, "verification") == z3.sat:
                model = solver.model()
                later = state_values(model, loop.next_state) if phase == "preservation" else None
                return Counterexample(phase, state_values(model, loop.state), later)
            if limit is not None:
                solver.pop()
    return None


def solve(loop: Loop, case: str, k: int | None, timeout_ms: int, max_rounds: int | None) -> Run:
    if timeout_ms < 1 or (max_rounds is not None and max_rounds < 1):
        raise ValueError("positive time and round budgets required")
    budget = Budget(timeout_ms)
    examples = []
    status, reason, invariant = "UNKNOWN", "candidate round budget exhausted", ""
    selection = 0.0
    rounds = 0
    try:
        sequence = count(1) if max_rounds is None else range(1, max_rounds + 1)
        for rounds in sequence:
            start = monotonic()
            try:
                tree = Learner(len(loop.names), examples, budget).learn()
            finally:
                selection += monotonic() - start
            ex = teach(loop, tree, budget)
            budget.remaining_ms()
            if ex is None:
                invariant = display(tree, loop.names)
                budget.remaining_ms()
                status, reason = "PROVED", "all three verification conditions valid"
                break
            examples.append(ex)
    except SearchStopped as stop:
        reason, invariant = str(stop), ""
    return Run(case, "unclassified", k, "ice-dt", status, reason,
               (monotonic() - budget.started) * 1000, rounds=rounds,
               queries=budget.queries["verification"], selection_ms=round(selection * 1000, 3),
               invariant=invariant, positive=sum(e.phase == "initialization" for e in examples),
               negative=sum(e.phase == "exit" for e in examples),
               implications=sum(e.phase == "preservation" for e in examples))
