"""Recover complete concrete ICE paths and replay error certificates independently."""

from __future__ import annotations

import hashlib
import json
from collections import defaultdict, deque
from typing import Iterable

import z3

from .ice import Budget, Counterexample, SearchStopped
from .model import Loop

State = tuple[int, ...]
SCHEMA = "loopinv-trace-v1"
SOURCES = ("ice-graph", "short-trace", "bmc", "reference")


class TraceFound(SearchStopped):
    """A candidate execution, still requiring independent replay."""

    def __init__(self, states: list[State], source: str):
        super().__init__("conflicting ICE examples" + (" on a short trace" if source == "short-trace" else ""))
        self.states = states
        self.source = source


def find_path(history: Iterable[Counterexample]) -> list[State] | None:
    """Multi-source BFS. Never merge states by their predicate valuations."""
    edges = defaultdict(list)
    parent: dict[State, State | None] = {}
    goals = set()
    for item in history:
        if item.phase == "initialization":
            parent[item.state] = None
        elif item.phase == "preservation" and item.next_state is not None:
            edges[item.state].append(item.next_state)
        elif item.phase == "exit":
            goals.add(item.state)
    queue = deque(parent)
    while queue:
        state = queue.popleft()
        if state in goals:
            path = [state]
            while (previous := parent[path[-1]]) is not None:
                path.append(previous)
            return path[::-1]
        for successor in edges[state]:
            if successor not in parent:
                parent[successor] = state
                queue.append(successor)
    return None


def program_digest(loop: Loop) -> str:
    # Bind variable order, ordered branch equations and exit semantics to the certificate.
    formulas = (loop.precondition, loop.guard, loop.transition, loop.exit_condition, loop.postcondition)
    data = [loop.names, *(expr.sexpr() for expr in formulas)]
    return hashlib.sha256(json.dumps(data, separators=(",", ":")).encode()).hexdigest()


def _holds(formula, variables, values) -> bool:
    pairs = zip(variables, map(z3.IntVal, values), strict=True)
    return z3.is_true(z3.simplify(z3.substitute(formula, *pairs)))


def _replay(loop: Loop, states: list, branches: list | None, budget: Budget) -> list[int]:
    """Check ground formulas from the input. Only the producer may infer branch numbers."""
    if not states or any(type(row) is not list or len(row) != len(loop.names)
                         or any(type(x) is not int for x in row) for row in states):
        raise ValueError("expected complete integer states")
    if not _holds(loop.precondition, loop.state, states[0]):
        raise ValueError("invalid initial state")
    # parse_loop preserves branch order, including the single-branch case.
    alternatives = loop.transition.children()
    chosen = []
    for i, (before, after) in enumerate(zip(states, states[1:])):
        budget.remaining_ms()
        if not _holds(loop.guard, loop.state, before):
            raise ValueError(f"guard is false at step {i}")
        options = range(1, len(alternatives) + 1) if branches is None else [branches[i]]
        for number in options:
            if (type(number) is int and 1 <= number <= len(alternatives)
                    and _holds(alternatives[number - 1], loop.state + loop.next_state, before + after)):
                chosen.append(number)
                break
        else:
            raise ValueError(f"invalid branch or update at step {i}")
    if not _holds(z3.And(loop.exit_condition, z3.Not(loop.postcondition)), loop.state, states[-1]):
        raise ValueError("last state is not an erroneous exit")
    budget.remaining_ms()
    return chosen


def certify(loop: Loop, points: list[State], source: str, budget: Budget) -> dict:
    budget.remaining_ms()
    if source not in SOURCES:
        raise ValueError("unknown trace source")
    states = [list(point) for point in points]
    digest = program_digest(loop)
    branches = _replay(loop, states, None, budget)
    return dict(schema=SCHEMA, program_sha256=digest, variables=list(loop.names), states=states,
                branches=branches, depth=len(branches), source=source)


def check_trace(loop: Loop, trace: dict, budget: Budget | None = None) -> None:
    """Raise ValueError on invalid evidence and SearchStopped on timeout."""
    budget = budget or Budget(10000)
    budget.remaining_ms()
    if (type(trace) is not dict or trace.get("schema") != SCHEMA or trace.get("source") not in SOURCES
            or trace.get("variables") != list(loop.names) or trace.get("program_sha256") != program_digest(loop)):
        raise ValueError("certificate header does not match the program")
    depth = trace.get("depth")
    states, branches = trace.get("states"), trace.get("branches")
    if (type(depth) is not int or depth < 0 or type(states) is not list or len(states) != depth + 1
            or type(branches) is not list or len(branches) != depth):
        raise ValueError("inconsistent trace length")
    _replay(loop, states, branches, budget)
