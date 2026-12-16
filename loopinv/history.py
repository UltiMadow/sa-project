"""Immutable, program-bound snapshots for paired ICE-guided searches."""

from __future__ import annotations

from dataclasses import dataclass
from itertools import islice
from typing import Iterable

import z3

from .ice import Counterexample
from .model import Loop
from .trace import _holds, program_digest


@dataclass(frozen=True)
class Snapshot:
    program_sha256: str
    variables: tuple[str, ...]
    examples: tuple[Counterexample, ...]

    @classmethod
    def capture(cls, loop: Loop, history: Iterable[Counterexample], limit: int | None = None):
        if limit is not None and (type(limit) is not int or limit < 0):
            raise ValueError("history limit must be nonnegative")
        return cls(program_digest(loop), loop.names, tuple(islice(history, limit)))

    def export(self):
        return dict(schema="loopinv-ice-v1", program_sha256=self.program_sha256, variables=list(self.variables),
                    examples=[[e.phase, list(e.state), None if e.next_state is None else list(e.next_state)]
                              for e in self.examples])

    @classmethod
    def load(cls, loop: Loop, data: dict, limit: int | None = None):
        if (type(data) is not dict or data.get("schema") != "loopinv-ice-v1"
                or data.get("program_sha256") != program_digest(loop)
                or data.get("variables") != list(loop.names) or type(data.get("examples")) is not list):
            raise ValueError("ICE snapshot header does not match this program")

        def point(values):
            if (type(values) is not list or len(values) != len(loop.names)
                    or any(type(x) is not int for x in values)):
                raise ValueError("expected a complete integer state")
            return tuple(values)

        def examples():
            for row in data["examples"]:
                if type(row) is not list or len(row) != 3 or row[0] not in (
                        "initialization", "preservation", "exit"):
                    raise ValueError("malformed ICE example")
                phase, before, after = row
                if (phase == "preservation") != (after is not None):
                    raise ValueError("only preservation examples must have two states")
                yield Counterexample(phase, point(before), None if after is None else point(after))

        return cls.capture(loop, examples(), limit)

    def validate(self, loop: Loop):
        """Recheck every supplied example against the input, without relying on an invariant."""
        if self.program_sha256 != program_digest(loop) or self.variables != loop.names:
            raise ValueError("snapshot belongs to a different loop")
        step = z3.And(loop.guard, loop.transition)
        bad = z3.And(loop.exit_condition, z3.Not(loop.postcondition))
        for e in self.examples:
            if e.phase == "preservation":
                valid = e.next_state is not None and _holds(
                    step, loop.state + loop.next_state, e.state + e.next_state)
            elif e.phase in ("initialization", "exit"):
                formula = bad if e.phase == "exit" else loop.precondition
                valid = e.next_state is None and _holds(formula, loop.state, e.state)
            else:
                valid = False
            if not valid:
                raise ValueError("invalid ICE example")
