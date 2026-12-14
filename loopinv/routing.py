"""Use observed ICE failures to route work between existing search spaces."""

from __future__ import annotations

from collections import Counter
from time import monotonic

from .ice import Budget, Candidate, Disjunction, Predicate
from .masks import choose_helpers, viable_mask

POLICIES = ("sequential", "compact", "skip", "adaptive")
WINDOW = 8
TRIGGER = 6
PROBE_ROUNDS = 8
PROBE_PAIRS = 128
MASK_PAIRS = 65536


def tight_atoms(atoms: tuple[Predicate, ...]) -> tuple[Predicate, ...]:
    """Keep one tight bound per parallel direction in the temporary pool only."""
    kept = {}
    for atom in atoms:
        if atom.equality:
            kept[atom] = atom
            continue
        key = atom.coefficients, atom.negated
        old = kept.get(key)
        if old is None or (atom.bound > old.bound if atom.negated else atom.bound < old.bound):
            kept[key] = atom
    return tuple(kept.values())


def rejects(pool, state) -> int:
    return sum(1 << i for i, atom in enumerate(pool) if not atom.holds(state))


def rejection_table(history, mask, budget: Budget) -> tuple[list, list, list]:
    positive, negative, edges = [], [], []
    cache = {}

    def bits(point):
        if point not in cache:
            budget.remaining_ms()
            cache[point] = mask(point)
        return cache[point]

    for e in history:
        before = bits(e.state)
        if e.phase == "initialization":
            positive.append(before)
        elif e.next_state is not None:
            edges.append((before, bits(e.next_state)))
        else:
            negative.append(before)
    return positive, negative, edges


def covers_history(pool, entry, post, history, budget: Budget) -> bool:
    """Test a superset: all pool atoms plus arbitrarily many entry/exit clauses.

    A clause is false exactly when both arms are false. Use one block of bits
    for each entry arm. Keeping self-pairs and reverse duplicates is harmless
    for this one-way impossibility test.
    """
    n, width = len(pool), len(post)

    def mask(point):
        left, right = rejects(entry, point), rejects(post, point)
        result = rejects(pool, point)
        while left and right:
            bit = left & -left
            result |= right << (n + (bit.bit_length() - 1) * width)
            left ^= bit
        return result

    available = (1 << (n + len(entry) * width)) - 1
    rows = rejection_table(history, mask, budget)
    return viable_mask(available, *rows, budget) is not None


class StageRouter:
    """A bounded detour on repeated feedback, and a certified shortcut after UNSAT."""

    def __init__(self, policy: str):
        if policy not in POLICIES:
            raise ValueError("unknown stage policy")
        self.policy = policy
        self.trigger = ""
        self.probes = 0
        self.probing = False
        self.fallback = ""
        self.checks = self.skipped = 0
        self.elapsed = 0.0
        self.last_checked = -1
        self.events = []

    def probe(self, search, budget: Budget) -> tuple[Candidate, ...] | None:
        if self.policy not in ("compact", "adaptive") or self.fallback or len(search.history) < WINDOW:
            return None
        if not self.trigger:
            phases = Counter(e.phase for e in search.history[-WINDOW:])
            phase, count = phases.most_common(1)[0]
            if count < TRIGGER or (phase == "exit" and not search.clauses):
                return None
            self.trigger = phase
            self.events.append(("probe", len(search.history), phase, len(search.clauses)))
        self.probing = False
        if self.probes >= PROBE_ROUNDS:
            self.fallback = "round-cap"
            return None

        start = monotonic()
        try:
            post = tight_atoms(search.exit_atoms)
            entry = tight_atoms(search.entry)
            # A preservation plateau may only need a postcondition atom that
            # the unconstrained optimizer has not selected yet.
            pool = list(post) if self.trigger == "preservation" else []
            if search.limit and len(entry) * len(post) <= PROBE_PAIRS:
                pool.extend(Disjunction(*sorted((a, b))) for a in entry for b in post if a != b)
            if not pool:
                self.fallback = "no-pool"
                return None
            pool = list(dict.fromkeys(pool))
            if self.trigger == "preservation":
                # choose_helpers prefers later candidates when coverage ties.
                pool.reverse()
            rows = rejection_table(search.history, lambda p: rejects(pool, p), budget)
            selected = choose_helpers((1 << len(pool)) - 1, *rows, budget)
            if not selected:
                self.fallback = "no-match"
                return None
            candidate = tuple(a for i, a in enumerate(pool) if selected & (1 << i))
            if sum(isinstance(a, Disjunction) for a in candidate) > search.limit:
                self.fallback = "clause-cap"
                return None
            self.probes += 1
            self.probing = True
            return candidate
        finally:
            self.elapsed += monotonic() - start

    def skip_remaining(self, search, budget: Budget) -> bool:
        remaining = min(search.available, search.limit) - len(search.clauses)
        if (self.policy not in ("skip", "adaptive") or remaining <= 0 or len(search.history) == self.last_checked
                or len(search.entry) * len(search.exit_atoms) > MASK_PAIRS):
            return False
        start = monotonic()
        try:
            self.last_checked = len(search.history)
            self.checks += 1
            if covers_history(search.pool, search.entry, search.exit_atoms, search.history, budget):
                return False
            self.skipped = remaining
            self.events.append(("linear", len(search.history), "no-separator", remaining))
            return True
        finally:
            self.elapsed += monotonic() - start

    def statistics(self) -> dict:
        return dict(policy=self.policy, trigger=self.trigger, probes=self.probes, last_probe=self.probing,
                    fallback=self.fallback, checks=self.checks, skipped=self.skipped,
                    events=self.events, routing_ms=round(self.elapsed * 1000, 3))
