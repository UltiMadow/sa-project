"""On-demand ICE clauses over the existing guard and integer comparison columns."""

from __future__ import annotations

from time import monotonic

import z3

from . import steady
from .guarded import GuardedSearch, MAX_CLAUSES
from .ice import Budget, Disjunction, SearchStopped
from .synthesis import obligations, verify

CONTINUED = "continued guard search verified all three conditions"
BOOLEAN = "Boolean pairs verified all three conditions"
ARITHMETIC = "arithmetic disjunctions verified all three conditions"
COMPACT = "compact separator search verified all three conditions"
MAX_EXTRA_ROUNDS = 384
REPAIR_LIMIT = 96


def indices(mask):
    while mask:
        bit = mask & -mask
        yield bit.bit_length()-1
        mask ^= bit


def compact_selection(bank, clauses, budget):
    """Re-select from a consistent oversize conjunction using just sample masks.

    A point's new mask names the selected clauses that exclude it. An implication
    p -> q permits removing the last blocker of p only if q is also accepted.
    """
    points = set(bank.positives + bank.negatives)
    points.update(v for edge in bank.edges for v in edge)
    blocked = {}
    for p in points:
        budget.remaining_ms()
        blocked[p] = sum(1 << k for k, (i, j) in enumerate(clauses)
                         if (i == -1 or (p >> i) & 1) and (p >> j) & 1)

    def consistent(mask):
        return (all(not blocked[p] & mask for p in bank.positives)
                and all(blocked[p] & mask for p in bank.negatives)
                and all(blocked[p] & mask or not blocked[q] & mask for p, q in bank.edges))

    full = (1 << len(clauses))-1
    if not consistent(full):
        raise ValueError("inconsistent separator")
    live = full
    for i in reversed(range(len(clauses))):
        budget.remaining_ms()
        if consistent(live ^ (1 << i)):
            live ^= 1 << i

    if live.bit_count() > MAX_CLAUSES:
        # Mutually dependent blockers may only be removable as a group.
        # Start from the empty set and repair outstanding negatives/edges.
        from .guarded import repair
        alt = repair(full, [blocked[p] for p in bank.negatives],
                     [(blocked[p], blocked[q]) for p, q in bank.edges], budget)
        if alt is not None and alt.bit_count() < live.bit_count() and consistent(alt):
            live = alt
    return [clauses[i] for i in indices(live)]


class Separators:
    """Rows of a virtual pair matrix. Each row stores possible right operands.

    Row -1 holds the original columns. A pair can exclude a point iff both
    operands reject it. Drop any pair that excludes a required point. A row is
    computed only if its left operand rejects an outstanding obligation.
    """

    def __init__(self, bank, arithmetic, budget):
        self.bank = bank
        self.arithmetic = arithmetic
        self.budget = budget
        self.required = list(dict.fromkeys(bank.positives))
        self.bits = (1 << bank.prefix)-1
        self.numbers = ((1 << bank.block)-1) << bank.prefix
        self.full = (1 << bank.levels[-1])-1
        self.rows = {}
        self.visited = 0

    def partners(self, left):
        b = self.bank
        if left == -1:
            return self.full
        if left < b.prefix:
            # An earlier bit can pair with a later bit, or with the later
            # bit guarding a comparison. Never repeat the same guard.
            start = 2*(left//2+1)
            skip = b.prefix + (1+start)*b.block
            return (self.bits & (-1 << start)) | (self.full & (-1 << skip))
        # Distinct directions only. Bounds on the same axis are nested.
        n = len(b.constants)
        start = b.prefix + ((left-b.prefix)//n+1)*n
        return self.numbers & (-1 << start)

    def viable(self, left):
        if left not in self.rows:
            self.budget.remaining_ms()
            self.visited += 1
            live = self.partners(left)
            for p in self.required:
                if left == -1 or p >> left & 1:
                    live &= ~p
                    if not live:
                        break
            self.rows[left] = live
        return self.rows[left]

    def options(self, target):
        # Keep the old language first, then prefer simple Boolean relationships.
        if self.viable(-1) & target:
            return -1, self.rows[-1] & target
        for left in indices(self.bits & target):
            choices = self.viable(left) & target
            if choices:
                return left, choices
        if self.arithmetic:
            for left in indices(self.numbers & target):
                choices = self.viable(left) & target
                if choices:
                    return left, choices
        return -1, 0

    def close(self):
        # If no remaining clause excludes p, every consistent conjunction
        # accepts it. Therefore p => q forces q. Cached rows shrink monotonically.
        seen = set(self.required)
        while True:
            self.budget.remaining_ms()
            changed = False
            for p, q in self.bank.edges:
                if q in seen or self.options(p)[1]:
                    continue
                self.required.append(q)
                seen.add(q)
                changed = True
                for left, live in self.rows.items():
                    if left == -1 or q >> left & 1:
                        self.rows[left] = live & ~q
            if not changed:
                return all(self.options(p)[1] for p in self.bank.negatives)

    def select(self, *, repair_stats=None):
        if not self.close():
            return None
        # A selected row is represented by a mask of its selected partners.
        selected = {}

        def rejected(p):
            return any((left == -1 or p >> left & 1) and p & mask for left, mask in selected.items())

        limit = MAX_CLAUSES if repair_stats is None else REPAIR_LIMIT
        for count in range(limit+1):
            self.budget.remaining_ms()
            missing = [p for p in self.bank.negatives if not rejected(p)]
            missing.extend(p for p, q in self.bank.edges if not rejected(p) and rejected(q))
            if not missing:
                result = [(left, right) for left, mask in selected.items() for right in indices(mask)]
                if count > MAX_CLAUSES:
                    kept = compact_selection(self.bank, result, self.budget)
                    repair_stats["compact_rounds"] = repair_stats.get("compact_rounds", 0) + 1
                    repair_stats["removed"] = repair_stats.get("removed", 0) + count - len(kept)
                    repair_stats["max_kept"] = max(repair_stats.get("max_kept", 0), len(kept))
                    return kept
                return result
            if count == limit:
                return None
            left, choices = self.options(missing[0])
            if not choices:
                return None
            for p in missing[1:]:
                if left == -1 or p >> left & 1:
                    choices = choices & p or choices
            for p, q in self.bank.edges:
                if (left == -1 or q >> left & 1) and not rejected(p):
                    before = p if left == -1 or p >> left & 1 else 0
                    choices = choices & (before | ~q) or choices
            selected[left] = selected.get(left, 0) | (choices & -choices)
        return None

    def decode(self, pair):
        left, right = pair
        item = self.bank.decode(right)
        return item if left == -1 else Disjunction(self.bank.decode(left), item)


def learn(loop, bank, history, arithmetic, budget, stats, *, incremental=None, compact=False, progress=None,
          reuse_pairs=False):
    """Resume E's masks, escalating only when the previous tier cannot fit."""
    expanded = False
    numeric = not bank.bits
    engines = {}
    checkpoint = monotonic() if stats.get("pace_guards") else None
    for i in range(MAX_EXTRA_ROUNDS if progress is None else 2*MAX_EXTRA_ROUNDS):
        budget.remaining_ms()
        reason = CONTINUED
        if not expanded:
            candidate = bank.select(history, budget)
            if candidate is None:
                expanded = True
        if expanded:
            bank.observe(history, budget)
            while True:
                if reuse_pairs:
                    from .incremental_pairs import IncrementalPairs
                    if numeric not in engines:
                        engines[numeric] = IncrementalPairs(bank,numeric,budget)
                    engine = engines[numeric]
                else:
                    engine = Separators(bank, numeric, budget)
                # Preserve the original Boolean -> numeric escalation. Only
                # the final language can spend time repairing an oversize fit.
                selected = engine.select(repair_stats=stats) if compact and numeric else engine.select()
                stats["rows_scanned"] += engine.visited
                if reuse_pairs:
                    stats["reused_examples"] = sum(e.reused for e in engines.values())
                    stats["closure_scans"] = sum(e.scans for e in engines.values())
                if selected is not None:
                    break
                if numeric or not arithmetic:
                    return None
                numeric = True
            stats["expanded_rounds"] += 1
            bool_pairs = sum(0 <= i < bank.prefix and j < bank.prefix for i, j in selected)
            doubles = sum(0 <= i < bank.prefix <= j for i, j in selected)
            comparisons = sum(i >= bank.prefix for i, _ in selected)
            stats.update(boolean_pairs=bool_pairs, double_guards=doubles, arithmetic_pairs=comparisons)
            if comparisons:
                reason = ARITHMETIC
            elif bool_pairs or doubles:
                reason = BOOLEAN
            candidate = tuple(engine.decode(pair) for pair in selected)
        stats["rounds"] += 1
        if incremental is not None and not expanded:
            example = incremental.verify(candidate, budget)
        else:
            example = verify(loop, obligations(loop, candidate), budget)
        if example is None:
            if stats.get("compact_rounds"):
                reason = COMPACT
            return reason, " and ".join(c.display(loop.names) for c in candidate) or "True"
        history.append(example)
        if checkpoint is not None and steady.yield_to_repair(
                i+1,stats["expanded_rounds"],monotonic()-checkpoint):
            stats["guard_yield"] = i+1
            break
        if progress is not None and not progress.record(example, i+1, MAX_EXTRA_ROUNDS):
            break
    return None


def attempt(loop, first, arithmetic, wall, *, ranked=None, stable=False, compact=False,
            multiguard=False, adaptive=False, protected=False, early=None, shared=None, extend=False,
            cache_certificate=False, cache_atoms=False, provenance=None, refinement=None, deferred=False, lazy=False,
            reuse_pairs=False, keep_conflict=False, restart_mode="zone-deep", progress_budget=False, mixed=None):
    """Leave time for trace completion and final checking on the original CHCs."""
    if (len(loop.relation_arities) != 1 or not loop.relation_arities[0]
            or not (loop.bool_slots or arithmetic)):
        return None, {}, ()
    started = monotonic()
    left = wall.deadline-started
    if left < .25:
        return None, {}, ()
    budget = Budget(1)
    budget.deadline = started + min(5.5, .70*left)
    protected_tail = mixed in steady.PROFILES and steady.wide_projection(loop)
    history = list(first.history)
    stats = dict(rounds=0, rows_scanned=0, expanded_rounds=0, boolean_pairs=0,
                 double_guards=0, arithmetic_pairs=0, seed_samples=len(history))
    if early:
        from .headroom import proof_end
        end = proof_end(started, wall.deadline, budget.deadline, early)
        stats["prefix_grant_ms"] = round(1000*(end-budget.deadline), 3)
        budget.deadline = end
    result = None
    guard_start = None
    try:
        if ranked is not None and loop.bool_slots:
            from .ranked import attempt as focus
            stats["focus"] = {}
            result = focus(loop, history, ranked, budget, stats["focus"])
            stats["rounds"] += stats["focus"].get("rounds", 0)
        if result is None and multiguard and len(loop.bool_slots) >= 2:
            from .contexts import MAX_BITS, attempt as contexts
            if lazy:
                seed = tuple(history)
            # Steady keeps the original uninstrumented guard path on
            # projected contexts. Capture evidence on a failed search below.
            local = mixed in ("context-split", "context-axis", "context-affine")
            record_now = keep_conflict and lazy and deferred and (len(loop.bool_slots)<=MAX_BITS or local)
            if (refinement or (deferred and not lazy) or record_now) and provenance is None:
                from .provenance import Recorder
                provenance = Recorder()
            stats["contexts"] = {}
            result = contexts(loop, history, budget, stats["contexts"], adaptive=adaptive,
                              protected_wall=wall if protected else None, shared=shared, extend=extend,
                              cache_certificate=cache_certificate,cache_atoms=cache_atoms,
                              provenance=provenance,capture_final=record_now,progress_budget=progress_budget,
                              flowing=bool(mixed))
            stats["rounds"] += stats["contexts"].get("rounds", 0)
            if record_now and provenance.log and provenance.log["collision"]:
                stats["first_conflict"] = len(provenance.log["events"])
                if mixed in steady.PROFILES:
                    window = steady.repair_window(loop)
                    budget.deadline = min(budget.deadline, max(monotonic()+.55,wall.deadline-window))
                    stats["repair_window_s"] = window
                    if mixed in steady.EARLY_REPAIR:
                        stats["pace_guards"] = True
                elif (mixed in ("context-axis","context-affine") and len(loop.bool_slots)<=MAX_BITS
                        and len(loop.state)-len(loop.bool_slots)>10):
                    # Full control projection with omitted integers. Reserve a
                    # restart while retaining at least a short guarded search.
                    end = max(monotonic()+.55, wall.deadline-4.55)
                    budget.deadline = min(budget.deadline, end)
                    stats["reserved_axis"] = True
                elif (mixed=="context-affine" and len(loop.bool_slots)<=MAX_BITS
                      and len(loop.state)-len(loop.bool_slots)>=4):
                    budget.deadline = min(budget.deadline, max(monotonic()+.55,wall.deadline-4.0))
                    stats["reserved_affine"] = True
            if refinement and not result and provenance.log and provenance.log["collision"]:
                from .zone_refinement import attempt as restart
                stats["partitions"] = {}
                result = restart(loop,provenance.log,budget,stats["partitions"],refinement)
        if result is None:
            progress = None
            if adaptive:
                from .progress import Refinement
                progress = Refinement(budget, wall.deadline-1.25, stats)
            if mixed in steady.EARLY_REPAIR:
                guard_start = monotonic()
                stats["guard_left_ms"] = round(1000*(wall.deadline-guard_start),3)
            atoms, post = first.guard_basis
            if stable and loop.bool_slots:
                from .stability import GrowingSearch, IncrementalChecks
                bank = GrowingSearch(loop, atoms, budget, post)
                result = learn(loop, bank, history, arithmetic, budget, stats,
                               incremental=IncrementalChecks(loop), compact=compact, progress=progress,
                               reuse_pairs=reuse_pairs)
            else:
                bank = GuardedSearch(loop, atoms, budget, post)
                result = learn(loop, bank, history, arithmetic, budget, stats, compact=compact, progress=progress,
                               reuse_pairs=reuse_pairs)
        stats["stop"] = "proved" if result else "no hypothesis or round limit"
    except (SearchStopped, ValueError, z3.Z3Exception) as exc:
        stats["stop"] = str(exc)[:120]
    if guard_start is not None:
        stats["guard_ms"] = round(1000*(monotonic()-guard_start),3)
    if (lazy and result is None and provenance is None and wall.deadline-monotonic() > (steady.TRACE_RESERVE if protected_tail else 1.2)
            and stats.get("contexts",{}).get("stop") in ("negative included","unsafe abstraction")):
        # Collect source models only after the unchanged guard learner has failed.
        from .contexts import refine
        from .provenance import Recorder
        provenance = Recorder()
        retry = Budget(450)
        if protected_tail:
            retry.deadline = min(retry.deadline, wall.deadline-steady.TRACE_RESERVE)
        stats["rebuild"] = {}
        try:
            result = refine(loop,seed,retry,stats["rebuild"],cache_certificate=True,
                            cache_atoms=True,provenance=provenance)
        except (SearchStopped, ValueError, z3.Z3Exception, RecursionError) as exc:
            stats["rebuild"]["stop"] = str(exc)[:120]
        for key,n in retry.queries.items():
            budget.queries[key] += n
        if result:
            stats["stop"] = "proved"
    if (mixed in ("context-split", "context-axis", "context-affine", *steady.PROFILES) and result is None and provenance is not None and provenance.log
            and provenance.log["collision"] and wall.deadline-monotonic() > (1.75 if protected_tail else 1.15)):
        from .context_repair import attempt as repair
        stats["refine"] = {}
        if mixed in steady.EARLY_REPAIR:
            stats["repair_left_ms"] = round(1000*(wall.deadline-monotonic()),3)
        result = repair(loop, provenance.log, wall, budget, stats["refine"], mixed)
        if result:
            stats["stop"] = "proved"
    if (deferred and result is None and provenance is not None and provenance.log
            and provenance.log["collision"] and wall.deadline-monotonic() > (1.8 if protected_tail else .95)):
        # Spend only time left after the original pair learner. The restart
        # itself leaves at least .65s to complete the error search.
        from .zone_refinement import attempt as restart
        stats["partitions"] = {}
        spare = Budget(2000)
        # zone_refinement retains .65s within its parent slice.
        if protected_tail:
            spare.deadline = min(spare.deadline,wall.deadline-steady.TRACE_RESERVE+.65)
        else:
            spare.deadline = min(wall.deadline,spare.deadline)
        result = restart(loop,provenance.log,spare,stats["partitions"],restart_mode)
        for key,n in spare.queries.items():
            budget.queries[key] += n
        if result:
            stats["stop"] = "proved"
    stats["elapsed_ms"] = round((monotonic()-started)*1000, 3)
    stats["queries"] = sum(budget.queries.values())
    return result, stats, tuple(history[len(first.history):])
