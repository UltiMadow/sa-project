"""Optional, per-search log of Boolean-context admissions. No global ICE facts."""

from __future__ import annotations

from dataclasses import dataclass

from .contexts import Regions
from .trace import State, program_digest


class Recorder:
    """Record chronological inputs, including enabled but redundant seed edges.

    Keep only Python values. The checker's replay reconstructs the old and new
    bounds instead of retaining the solver or copying all regions per update.
    """

    def __init__(self):
        self.log = None

    def begin(self, loop, regions):
        self.log = dict(program=program_digest(loop), bits=regions.bits, boolean=loop.bool_slots,
                        cuts=regions.cuts, axes=regions.axes, events=[], collision=None)

    def add(self, kind, index, before, point, changed):
        self.log["events"].append((kind, index, before, point, changed))

    def hit(self, kind, index, bad):
        self.log["collision"] = (kind, index, bad)


@dataclass(frozen=True)
class Admission:
    number: int  # one-based event id
    kind: str
    index: int  # zero-based history index or one-based refinement round
    source: State | None
    point: State
    key: tuple
    old: tuple | None
    levels: tuple

    @property
    def operation(self):
        if self.old is None:
            return "open"
        return "join" if self.old != self.levels else "redundant"


@dataclass(frozen=True)
class Link:
    version: Admission
    demand: State  # concrete source of the next step, or the exit witness
    used_at: int  # exclusive upper bound on available admissions


class History:
    """Replay a context log in temporal order, rejecting invented dependencies."""

    def __init__(self, loop, log, *, bank=None):
        self.loop = loop
        self.bank = bank = bank if bank is not None else Regions(loop, ())
        if (not log or log["program"] != program_digest(loop) or not log["collision"]
                or tuple(log["boolean"]) != loop.bool_slots or list(log["cuts"]) != bank.cuts
                or list(map(tuple,log["axes"])) != bank.axes):
            raise ValueError("wrong program, domain or incomplete log")
        bits = tuple(log["bits"])
        if len(set(bits)) != len(bank.bits) or len(bits) != len(bank.bits) or not set(bits) <= set(loop.bool_slots):
            raise ValueError("invalid Boolean projection")
        bank.bits = bits
        self.events = []
        self.by_key = {}

        def point(values):
            if (len(values) != len(loop.state) or any(type(v) is not int for v in values)
                    or any(values[i] not in (0,1) for i in loop.bool_slots)):
                raise ValueError("invalid state in provenance")
            return tuple(values)

        rounds = 0
        for n, (kind, index, source, dest, changed) in enumerate(log["events"], 1):
            if (kind not in ("init", "step", "seed-init", "seed-step")
                    or kind.endswith("init") != (source is None) or type(index) is not int or index < 0):
                raise ValueError("invalid admission")
            if kind.startswith("seed-"):
                if rounds:
                    raise ValueError("late seed")
            else:
                rounds += 1
                if index != rounds or not changed:
                    raise ValueError("invalid query order")
            if source is not None:
                source = point(source)
                if not bank.includes(source):
                    raise ValueError("step used a source outside its prior region")
            dest = point(dest)
            key = bank.key(dest)
            old = bank.levels.get(key)
            if bank.admit(dest) is not changed:
                raise ValueError("inconsistent region change")
            item = Admission(n, kind, index, source, dest, key, old, bank.levels[key])
            self.events.append(item)
            self.by_key.setdefault(key, []).append(item)
        self.origin, self.index, bad = log["collision"]
        self.bad = point(bad)
        if (not bank.includes(self.bad) or
                not ((self.origin == "seed-exit" and not rounds) or
                     (self.origin == "exit" and self.index == rounds+1))):
            raise ValueError("invalid or uncovered exit")

    def cover(self, point, before):
        """Earliest region version covering the demanded point, never a later join."""
        vector = self.bank.vector(point)
        for item in self.by_key.get(self.bank.key(point), ()):
            if item.number >= before:
                break
            if all(x <= y for x,y in zip(vector, item.levels, strict=True)):
                return item
        raise ValueError("no earlier covering version")

    def path(self):
        """One causal explanation, not a claim that every abstract path is captured."""
        demand, before = self.bad, len(self.events)+1
        result = []
        while demand is not None:
            item = self.cover(demand, before)
            result.append(Link(item, demand, before))
            demand, before = item.source, item.number
        return result[::-1]

    def supports(self, link, *, at_use=False):
        limit = link.used_at if at_use else link.version.number+1
        return {e.point for e in self.by_key[link.version.key] if e.number < limit}
