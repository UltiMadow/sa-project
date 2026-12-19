"""Recover complete concrete ICE paths and replay error certificates independently."""

from __future__ import annotations

import hashlib
import json
from typing import Iterable

import z3

from .depth import SCHEDULED_MODES
from .graph import CounterexampleGraph, State
from .ice import Budget, Counterexample, SearchStopped
from .model import Loop

SCHEMA = "loopinv-trace-v1"
SEGMENT_SCHEMA = "loopinv-segments-v1"
ACCEL_MODES = ("accelerate-single", "accelerate")
GUIDED = ("prefix", "suffix", "bidirectional", *SCHEDULED_MODES)
SOURCES = ("context-path", "ice-graph", "short-trace", "periodic-prefix", "bmc", "reference", *GUIDED)


class TraceFound(SearchStopped):
    """A candidate execution, still requiring independent replay."""

    def __init__(self, states: list[State], source: str):
        message = "conflicting ICE examples" + (" on a short trace" if source == "short-trace" else "")
        super().__init__("error in periodic prefix" if source == "periodic-prefix" else message)
        self.states = states
        self.source = source


def find_path(history: Iterable[Counterexample]) -> list[State] | None:
    return CounterexampleGraph(history).complete()


def program_digest(loop: Loop) -> str:
    # Equivalent CHC projections can differ in the order of SMT atoms across runs.
    if loop.source_digest is not None:
        return loop.source_digest
    # Bind variable order, ordered branch equations and exit semantics to the certificate.
    formulas = (loop.precondition, loop.guard, loop.transition, loop.exit_condition, loop.postcondition)
    data = [loop.names, *(expr.sexpr() for expr in formulas)]
    return hashlib.sha256(json.dumps(data, separators=(",", ":")).encode()).hexdigest()


def _holds(formula, variables, values, budget=None) -> bool:
    pairs = zip(variables, (z3.IntVal(value, ctx=formula.ctx) for value in values), strict=True)
    ground = z3.simplify(z3.substitute(formula, *pairs))
    if z3.is_true(ground) or z3.is_false(ground):
        return z3.is_true(ground)
    # A closed existential edge may still need a local witness after the
    # two concrete frames are substituted. Never solve for a missing state.
    from .relational import symbols
    if symbols(ground):
        return False
    solver = z3.Solver(ctx=formula.ctx)
    solver.add(ground)
    return (budget or Budget(10000)).check(solver, "verification") == z3.sat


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
                    and _holds(alternatives[number - 1], loop.state + loop.next_state, before + after, budget)):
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


class InvalidSegment(ValueError):
    """A concrete counterexample to repeating the indicated word."""

    def __init__(self, segment, iteration):
        super().__init__(f"invalid transition in segment {segment} at repetition {iteration}")
        self.segment = segment
        self.iteration = iteration


def _check_segments(loop, trace, budget, deadline):
    # Deliberately use only the original SMT program, never the generator's
    # affine metadata, chosen endpoints or benchmark reference segments.
    if (set(trace) != {"schema", "source", "variables", "program_sha256", "depth", "initial", "segments"}
            or trace["source"] not in ACCEL_MODES or trace["variables"] != list(loop.names)
            or trace["program_sha256"] != program_digest(loop)):
        raise ValueError("invalid segmented certificate header")

    def vector(v):
        return type(v) is list and len(v) == len(loop.names) and all(type(x) is int for x in v)

    point, depth, segments = trace["initial"], trace["depth"], trace["segments"]
    if (type(depth) is not int or depth < 0 or not vector(point) or type(segments) is not list
            or not _holds(loop.precondition, loop.state, point)):
        raise ValueError("invalid depth or initial state")
    total = 0
    for index, segment in enumerate(segments):
        budget.remaining_ms(deadline)
        if type(segment) is not dict or set(segment) not in ({"repeat", "steps"}, {"repeat", "steps", "drift"}):
            raise ValueError("invalid segment")
        n, steps = segment["repeat"], segment["steps"]
        if type(n) is not int or n <= 0 or type(steps) is not list or not steps:
            raise ValueError("invalid repetition count or empty word")
        drift = segment.get("drift", [0]*len(point))
        if not vector(drift) or ("drift" in segment and len(steps) != 1):
            raise ValueError("invalid second difference")
        total += n * len(steps)
        if total > depth:
            raise ValueError("segment exceeds declared depth")
        stride = [0] * len(point)
        for step in steps:
            if (type(step) is not list or len(step) != 2 or type(step[0]) is not int
                    or not 1 <= step[0] <= loop.transition.num_args() or not vector(step[1])):
                raise ValueError("invalid branch or displacement")
            stride = [x+y for x, y in zip(stride, step[1])]
        i = z3.FreshInt("iteration", ctx=loop.guard.ctx)
        here = [a+i*d+(i*(i-1)/2)*q if q else a+i*d for a, d, q in zip(point, stride, drift)]
        failures = []
        for branch, delta in steps:
            budget.remaining_ms(deadline)
            after = [x+d+i*q if q else x+d for x, d, q in zip(here, delta, drift)]
            original = z3.And(loop.guard, loop.transition.arg(branch-1))
            valid = z3.substitute(original, *zip(loop.state + loop.next_state, here + after))
            failures.append(z3.Not(valid))
            here = after
        solver = z3.Solver(ctx=loop.guard.ctx)
        solver.add(i >= 0, i < n, z3.Or(*failures))
        if budget.check(solver, "verification", deadline=deadline) == z3.sat:
            raise InvalidSegment(index, solver.model().eval(i).as_long())
        point = [a+n*d+n*(n-1)//2*q for a, d, q in zip(point, stride, drift)]
    if total != depth or not _holds(z3.And(loop.exit_condition, z3.Not(loop.postcondition)), loop.state, point):
        raise ValueError("inconsistent depth or non-erroneous exit")
    budget.remaining_ms(deadline)


def check_trace(loop: Loop, trace: dict, budget: Budget | None = None, *, deadline=None) -> None:
    """Raise ValueError on invalid evidence and SearchStopped on timeout."""
    budget = budget or Budget(10000)
    budget.remaining_ms()
    if type(trace) is dict and trace.get("schema") == SEGMENT_SCHEMA:
        return _check_segments(loop, trace, budget, deadline)
    if (type(trace) is not dict or trace.get("schema") != SCHEMA or trace.get("source") not in SOURCES
            or trace.get("variables") != list(loop.names) or trace.get("program_sha256") != program_digest(loop)):
        raise ValueError("certificate header does not match the program")
    depth = trace.get("depth")
    states, branches = trace.get("states"), trace.get("branches")
    if (type(depth) is not int or depth < 0 or type(states) is not list or len(states) != depth + 1
            or type(branches) is not list or len(branches) != depth):
        raise ValueError("inconsistent trace length")
    _replay(loop, states, branches, budget)
