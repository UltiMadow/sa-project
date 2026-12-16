"""Whole-formula guesses before constructing the ICE atom pool."""

from __future__ import annotations

import ast
from dataclasses import asdict, dataclass
from time import monotonic
from typing import Sequence

import z3

from .ice import Budget, Counterexample, IceSearch
from .model import Loop

MODES = {"off": (), "post": ("Q",), "both-fresh": ("Q", "P_or_Q"),
         "both": ("Q", "P_or_Q"), "selective": ("Q", "P_or_Q")}


def at_entry(loop: Loop, state: tuple[int, ...]) -> bool:
    point = [(v, z3.IntVal(x)) for v, x in zip(loop.state, state)]
    return z3.is_true(z3.simplify(z3.substitute(loop.precondition, *point)))


@dataclass(frozen=True)
class PropertyCandidate:
    """A standalone Boolean hypothesis, never an extra symbolic clause or pool atom."""

    loop: Loop
    kind: str

    def encode(self, state: Sequence[z3.ArithRef]) -> z3.BoolRef:
        loop = self.loop
        formula = loop.postcondition
        if self.kind == "P_or_Q":
            formula = z3.Or(loop.precondition, formula)
        if state is loop.state:
            return formula
        return z3.substitute(formula, *zip(loop.state, state))

    def holds(self, state: Sequence[int]) -> bool:
        return z3.is_true(z3.simplify(self.encode(tuple(z3.IntVal(x) for x in state))))

    def display(self, names: tuple[str, ...]) -> str:
        syntax = self.loop.syntax
        if syntax is None or names != self.loop.names:
            raise ValueError("property candidate requires the original loop syntax")
        if not syntax.post_exact or (self.kind == "P_or_Q" and not syntax.entry_exact):
            raise ValueError("cannot print inexact property syntax")
        post = ast.unparse(syntax.exit)
        if self.kind == "P_or_Q":
            return f"(({ast.unparse(syntax.entry)}) or ({post}))"
        return f"({post})"


class PropertyGuide:
    def __init__(self, loop: Loop, mode: str):
        self.loop = loop
        self.mode = mode
        self.examples: list[Counterexample] = []
        self.stats = dict(mode=mode, attempts=[], hit="", replayed=0, queries=0, elapsed_ms=0.0)
        self.screened = False

    def try_candidate(self, kind: str, budget: Budget, obligations, verify):
        """Run the normal three checks and keep concrete failures for the learner."""
        start = monotonic()
        before = budget.queries["verification"]
        event = {"kind": kind, "outcome": "interrupted"}
        self.stats["attempts"].append(event)
        try:
            candidate = (PropertyCandidate(self.loop, kind),)
            checks = obligations(self.loop, candidate)
            example = verify(self.loop, checks, budget)
            budget.remaining_ms()
            if example is None:
                self.stats["hit"] = kind
                event["outcome"] = "proved"
                return candidate, checks
            event.update(outcome="refuted", example=asdict(example))
            keep = True
            if self.mode == "selective" and example.phase == "preservation":
                # A Q -> !Q edge also refutes P or Q if the successor is outside P.
                if kind == "Q" and not at_entry(self.loop, example.next_state):
                    self.screened = True
                    self.stats["screened"] = "P_or_Q"
                # Avoid steering the initial fit with edges from unconfirmed sources.
                keep = at_entry(self.loop, example.state)
            if keep and example not in self.examples:
                self.examples.append(example)
            return None
        finally:
            self.stats["queries"] += budget.queries["verification"] - before
            self.stats["elapsed_ms"] += (monotonic() - start) * 1000

    def seed(self, ice: IceSearch, budget: Budget) -> None:
        if self.mode == "both-fresh":
            return  # Ablation: identical probes, but start ordinary ICE without their samples.
        for example in self.examples:
            budget.remaining_ms()
            ice.refine(example)
            self.stats["replayed"] += 1
