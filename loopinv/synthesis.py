"""Generate predicates, combine them with ICE, and verify the result with Z3."""

from __future__ import annotations

import ast
from dataclasses import dataclass
from itertools import combinations
from time import monotonic
from typing import Iterable, Iterator

import z3

from .adaptive import AdaptiveIceSearch
from .affine import MODES as AFFINE_MODES, AffineGuide
from .algebra import nullspace
from .congruence import proof_solver
from .ice import Budget, Candidate, Counterexample, Disjunction, IceSearch, Predicate, SearchStopped, dot
from .linear import DEFAULT_BOUND, DEFAULT_SLOTS, LinearIceSearch
from .model import ExpressionParser, Linear, Loop
from .modular import MODES as MODULAR_MODES, ModularGuide
from .piecewise import PiecewiseGuide, SegmentEquality
from .periodic import PeriodicGuide, PhaseBound, PrefixTail
from .properties import MODES as PROPERTY_MODES, PropertyCandidate, PropertyGuide
from .quadratic import QuadraticGuide, SquareEquality, Trajectory
from .routing import POLICIES, StageRouter
from .scheduling import Interleaver
from .stages import LinearBudget
from .stride import StrideGuide, StrideInvariant
from .strengthen import StrengtheningSearch
from .templates import MODES as TEMPLATE_MODES, TemplateGuide
from .trace import TraceFound, certify


# Both disjunction strategies start from the same syntax-based pool.
ATOM_MODES = ("fixed", "updates", "guard", "guard-branch", "syntax")
MODES = (*ATOM_MODES, "disjunctive", "adaptive", "adaptive-linear")
SEARCHES = ("ice", "enumerate")


def state_values(model: z3.ModelRef, state: tuple[z3.ArithRef, ...]) -> tuple[int, ...]:
    return tuple(model.eval(variable, model_completion=True).as_long() for variable in state)


def fixed_predicates(loop: Loop, budget: Budget, *, unary: bool = False) -> list[Predicate]:
    width = len(loop.names)
    unit = [tuple(int(index == position) for index in range(width))
            for position in range(width)]
    directions = unit + [tuple(-value for value in vector) for vector in unit]
    if not unary:
        directions.extend(tuple(a - b for a, b in zip(left, right))
                          for left in unit for right in unit if left != right)
    # The empty set is also expressible, for an inconsistent precondition.
    predicates = [Predicate((0,) * width, -1)]
    for direction in directions:
        budget.remaining_ms()
        predicates.extend(Predicate(direction, bound) for bound in loop.constants)
    return predicates


def update_equalities(loop: Loop, budget: Budget) -> list[Predicate]:
    if loop.deltas is None:
        return []
    solver = z3.Solver()
    solver.add(loop.precondition)
    if budget.check(solver, "generation") == z3.unsat:
        return []
    origin = state_values(solver.model(), loop.state)
    rows = list(loop.deltas)
    while True:
        budget.remaining_ms()
        basis = nullspace(rows, len(loop.state))
        if not basis:
            return []
        equalities = [Predicate(vector, dot(vector, origin), equality=True) for vector in basis]
        solver.push()
        solver.add(z3.Not(z3.And(*(item.encode(loop.state) for item in equalities))))
        if budget.check(solver, "generation") == z3.unsat:
            return equalities
        example = state_values(solver.model(), loop.state)
        solver.pop()
        # This entry difference lies outside the current span, so the rank increases.
        rows.append(tuple(value - start for value, start in zip(example, origin)))


def guard_predicates(loop: Loop, budget: Budget) -> list[Predicate]:
    if loop.deltas is None:
        return []
    candidates = []
    for bound in dict.fromkeys(loop.guard_bounds):
        direction = bound.coefficients
        if not any(direction):
            continue
        limit = -bound.constant + max(dot(direction, delta) for delta in loop.deltas)
        term = Linear(direction).encode(loop.state)
        entry_check = z3.Solver()
        entry_check.add(loop.precondition, term > limit)
        if budget.check(entry_check, "generation") == z3.sat:
            optimizer = z3.Optimize()
            optimizer.add(loop.precondition)
            objective = optimizer.maximize(term)
            if budget.check(optimizer, "generation") == z3.unsat:
                continue
            entry_bound = objective.upper()
            if not z3.is_int_value(entry_bound):
                continue
            limit = max(limit, entry_bound.as_long())
        candidates.append(Predicate(direction, limit))
    return candidates


def branch_guard_predicates(loop: Loop, budget: Budget) -> list[Predicate]:
    """Bound each guard expression over the entry and all guarded successor states."""
    directions = dict.fromkeys(bound.coefficients for bound in loop.guard_bounds
                               if any(bound.coefficients))
    if not directions:
        return []
    # Refinement is optional. Reserve the remainder of the budget for ICE and verification.
    allocation_ms = min(1000, budget.remaining_ms() // 5)
    if allocation_ms == 0:
        return []
    deadline = monotonic() + allocation_ms / 1000

    entry_on_next = z3.substitute(loop.precondition, *zip(loop.state, loop.next_state))
    covered = z3.Or(entry_on_next, z3.And(loop.guard, loop.transition))
    candidates = []
    for direction in directions:
        optimizer = z3.Optimize()
        optimizer.add(covered)
        objective = optimizer.maximize(Linear(direction).encode(loop.next_state))
        try:
            status = budget.check(optimizer, "generation", deadline=deadline)
        except SearchStopped:
            break
        if status == z3.unsat:
            break
        upper = objective.upper()
        if z3.is_int_value(upper):
            candidates.append(Predicate(direction, upper.as_long()))
    return candidates


def syntax_atoms(parser: ExpressionParser, expressions: Iterable[ast.expr],
                 budget: Budget) -> tuple[Predicate, ...]:
    """Mine syntax as hypotheses. Only the three verification queries establish validity."""
    atoms = {}
    for expression in expressions:
        for difference, operator in parser.comparisons(expression):
            budget.remaining_ms()
            if not any(difference.coefficients):
                continue
            atom = Predicate(difference.coefficients, -difference.constant,
                             equality=operator != "<=", negated=operator == "!=")
            atoms[atom] = None
            if operator == "==":
                # Each half may remain inductive even when the equality is lost.
                atoms[Predicate(atom.coefficients, atom.bound)] = None
                opposite = tuple(-coefficient for coefficient in atom.coefficients)
                atoms[Predicate(opposite, -atom.bound)] = None
    return tuple(atoms)


def restricted_disjunctions(entry: tuple[Predicate, ...], exit_atoms: tuple[Predicate, ...],
                            budget: Budget) -> Iterator[Disjunction]:
    for left in entry:
        for right in exit_atoms:
            budget.remaining_ms()
            if left != right:
                # Canonical order lets the candidate pool deduplicate p OR q and q OR p.
                yield Disjunction(*sorted((left, right)))


Hypothesis = tuple[Candidate | PropertyCandidate | SegmentEquality | PhaseBound | PrefixTail | StrideInvariant, ...]


def obligations(loop: Loop, candidate: Hypothesis) -> dict[str, z3.BoolRef]:
    now = z3.And(*(item.encode(loop.state) for item in candidate))
    later = z3.And(*(item.encode(loop.next_state) for item in candidate))
    return {
        "initialization": z3.And(loop.precondition, z3.Not(now)),
        "preservation": z3.And(now, loop.guard, loop.transition, z3.Not(later)),
        "exit": z3.And(now, loop.exit_condition, z3.Not(loop.postcondition)),
    }


def verify(loop: Loop, checks: dict[str, z3.BoolRef], budget: Budget, *,
           squares: bool = False) -> Counterexample | None:
    for phase, formula in checks.items():
        solver = proof_solver(squares=squares)
        solver.add(formula)
        if budget.check(solver, "verification") == z3.sat:
            model = solver.model()
            before = state_values(model, loop.state)
            after = state_values(model, loop.next_state) if phase == "preservation" else None
            return Counterexample(phase, before, after)
    return None


@dataclass
class Result:
    status: str
    reason: str
    invariant: Hypothesis | None
    checks: dict[str, z3.BoolRef]
    candidate_counts: dict[str, int]
    rounds: int
    queries: dict[str, int]
    elapsed_ms: float
    selection_ms: float = 0.0
    adaptive: dict[str, int] | None = None
    linear: dict | None = None
    schedule: dict | None = None
    properties: dict | None = None
    trace: dict | None = None
    replay_ms: float = 0.0
    history: tuple[Counterexample, ...] = ()
    piecewise: dict | None = None
    periodic: dict | None = None
    stride: dict | None = None
    quadratic: dict | None = None
    guard_basis: tuple = ((), ())


def synthesize(loop: Loop, *, mode: str = "guard", search: str = "ice",
               max_rounds: int = 128, timeout_ms: int = 10000,
               max_disjunctions: int = 3, max_linear: int = DEFAULT_SLOTS,
               coefficient_bound: int = DEFAULT_BOUND,
               linear_limits_ms: tuple[int, ...] | None = None, strengthen: bool = False,
               progress_per_fit: bool = False, linear_templates: str = "plain",
               derived_offsets: bool = False, stage_policy: str = "sequential",
               property_candidates: str = "off", modular: str = "off", affine: str = "off",
               phase_equalities: bool = False, recover_traces: bool = False,
               interleave: Interleaver | None = None, piecewise: bool = False,
               periodic: bool = False, stride: bool = False, quadratic: bool = False,
               independent_q: bool = False, layered: bool = False,
               partial_atoms: bool = False, guarded_linear: bool = False) -> Result:
    if mode not in MODES or search not in SEARCHES:
        raise ValueError("Unsupported synthesis mode or search")
    if max_rounds <= 0 or timeout_ms <= 0:
        raise ValueError("max_rounds and timeout_ms must be positive")

    if mode in ("adaptive", "adaptive-linear") and search != "ice":
        raise ValueError(f"{mode} mode requires --search ice")
    if guarded_linear and (not partial_atoms or mode != "adaptive-linear" or not loop.syntax):
        raise ValueError("guarded linear ICE requires partial atoms and adaptive-linear syntax")
    if layered and mode != "adaptive-linear":
        raise ValueError("layered candidates require adaptive-linear ICE")
    if recover_traces and mode not in ("adaptive", "adaptive-linear"):
        raise ValueError("trace recovery requires adaptive or adaptive-linear ICE")
    if max_linear < 0 or coefficient_bound < 1:
        raise ValueError("max_linear must be nonnegative and coefficient_bound must be positive")
    if max_disjunctions < 0:
        raise ValueError("max_disjunctions must be nonnegative")

    if linear_limits_ms is not None and mode != "adaptive-linear":
        raise ValueError("linear limits require adaptive-linear")
    if strengthen and mode != "adaptive-linear":
        raise ValueError("strengthening requires adaptive-linear")
    if linear_templates not in TEMPLATE_MODES or (linear_templates != "plain" and mode != "adaptive-linear"):
        raise ValueError("linear templates require adaptive-linear and a valid strategy")
    if derived_offsets and mode != "adaptive-linear":
        raise ValueError("derived offsets require adaptive-linear")
    if stage_policy not in POLICIES or (stage_policy != "sequential" and mode != "adaptive-linear"):
        raise ValueError("stage routing requires adaptive-linear and a valid policy")
    if property_candidates not in PROPERTY_MODES:
        raise ValueError("unknown property candidate mode")
    if modular not in MODULAR_MODES or (modular != "off" and mode != "adaptive-linear"):
        raise ValueError("modular candidates require adaptive-linear and a valid strategy")
    if affine not in AFFINE_MODES or (affine != "off" and (mode != "adaptive-linear" or not loop.syntax)):
        raise ValueError("affine guidance requires adaptive-linear, loop syntax and a valid strategy")
    if phase_equalities and (mode != "adaptive-linear" or not loop.syntax):
        raise ValueError("phase equalities require adaptive-linear and loop syntax")
    if (piecewise or periodic or stride or quadratic) and (mode != "adaptive-linear" or not loop.syntax):
        raise ValueError("phase guidance requires adaptive-linear and loop syntax")
    if property_candidates != "off" and (search != "ice" or loop.syntax is None):
        raise ValueError("property candidates require ICE and loop syntax")
    if progress_per_fit and not (strengthen and linear_limits_ms and len(linear_limits_ms) == 3):
        raise ValueError("progress per fit requires strengthening and a staged linear budget")
    budget = (Budget(timeout_ms) if linear_limits_ms is None
              else LinearBudget(timeout_ms, linear_limits_ms))
    schedule = budget if isinstance(budget, LinearBudget) else None
    if interleave is not None:
        if schedule is None or not recover_traces:
            raise ValueError("interleaving requires staged ICE with trace recovery")
        schedule.exclude_probe(0, interleave.wall.deadline)
    counts = {"fixed": 0, "updates": 0, "guard": 0}
    rounds = 0
    selection_ms = 0.0
    ice = None
    guarded = None
    guard_basis = ((), ())
    # Q does not need a printable P. Both checks still use the native entry.
    kinds = PROPERTY_MODES[property_candidates]
    if kinds and not loop.syntax.property_exact:
        kinds = ("Q",) if independent_q and loop.syntax.post_exact else ()
    properties = PropertyGuide(loop, property_candidates) if kinds else None
    segments = PiecewiseGuide() if piecewise else None
    strides = StrideGuide() if stride else None
    coupled = QuadraticGuide() if quadratic else None
    cycles = (PeriodicGuide(recover_traces=recover_traces,
                            max_depth=interleave.max_depth if interleave else None) if periodic else None)
    guides = tuple(g for g in (cycles, segments, strides, coupled) if g is not None)

    def result(reason: str, invariant: Hypothesis | None = None,
               checks: dict[str, z3.BoolRef] | None = None, *,
               trace: dict | None = None, replay_ms: float = 0.0) -> Result:
        linear = None
        if guarded is not None:
            counts.update(guarded.stats)
        if isinstance(ice, LinearIceSearch):
            if layered:
                counts["pairs"] = ice.added_pairs
            linear = ice.linear_statistics(budget)
            if ice.modular:
                counts["modular"] = len(ice.modular.stats["atoms"])
            if ice.phase:
                counts["conditional"] = len(ice.phase.stats["atoms"])
            if ice.affine:
                counts["affine"] = len(ice.affine.stats["atoms"])
            if ice.regional:
                counts["phase_equalities"] = len(ice.regional.stats["clauses"])
            linear["learned"] = (" and ".join(c.display(loop.names) for c in ice.fitted)
                                 if invariant is not None else "")
            if isinstance(ice, StrengtheningSearch):
                linear["progress_per_fit"] = progress_per_fit
                linear["strengthened_from"] = (" and ".join(c.display(loop.names) for c in ice.base)
                                               if invariant is not None else "")
        status = "PROVED" if invariant is not None else "VIOLATED" if trace is not None else "UNKNOWN"
        return Result(status, reason,
                      invariant, {} if checks is None else checks, counts, rounds,
                      budget.queries, (monotonic() - budget.started) * 1000, selection_ms,
                      ice.statistics() if isinstance(ice, AdaptiveIceSearch) else None, linear,
                      schedule.statistics() if schedule else None,
                      properties.stats if properties else None, trace, replay_ms,
                      tuple(ice.history) if isinstance(ice, AdaptiveIceSearch) else (),
                      segments.stats if segments else None,
                      cycles.stats if cycles else None,
                      strides.stats if strides else None,
                      coupled.stats if coupled else None, guard_basis)

    pool: dict[Candidate, None] = {}

    def add_candidates(stage: str, candidates: Iterable[Candidate]) -> None:
        previous = len(pool)
        for candidate in candidates:
            pool[candidate] = None
        counts[stage] = len(pool) - previous

    try:
        if properties:
            for kind in kinds:
                budget.remaining_ms()
                rounds += 1
                proof = properties.try_candidate(kind, budget, obligations, verify)
                if proof is not None:
                    return result("all three verification conditions are unsatisfiable", *proof)
                if rounds >= max_rounds:
                    return result("candidate round budget exhausted")
                if properties.screened:
                    break
        if interleave and interleave.early_ms:
            trace = interleave.before_pool(loop, schedule)
            if trace:
                return result("verified early error trace", trace=trace)
        active = ATOM_MODES[:ATOM_MODES.index(mode) + 1] if mode in ATOM_MODES else ATOM_MODES
        entry = exit_atoms = ()
        add_candidates("fixed", fixed_predicates(loop, budget, unary=layered))
        if "updates" in active:
            add_candidates("updates", update_equalities(loop, budget))
        if "guard" in active:
            add_candidates("guard", guard_predicates(loop, budget))
        if "guard-branch" in active:
            add_candidates("guard-branch", branch_guard_predicates(loop, budget))
        if "syntax" in active and loop.syntax is not None:
            parser = ExpressionParser(loop.names)
            entry = syntax_atoms(parser, (loop.syntax.entry,), budget)
            exit_atoms = syntax_atoms(parser, (loop.syntax.exit,), budget)
            conditions = syntax_atoms(parser, loop.syntax.conditions, budget)
            if partial_atoms:
                from .relational import partial_comparisons

                def recover(roots):
                    fragments = partial_comparisons(roots, loop.state, parser, budget)
                    return syntax_atoms(parser, fragments, budget)

                extra_entry = recover((loop.precondition,)) if not loop.syntax.entry_exact else ()
                extra_exit = recover((loop.postcondition,)) if not loop.syntax.post_exact else ()
                extra_guards = recover(loop.syntax.missed_guards)
                counts.update(partial_entry=len(extra_entry), partial_exit=len(extra_exit),
                              partial_guards=len(extra_guards))
                entry += extra_entry
                exit_atoms += extra_exit
                conditions += extra_guards
            add_candidates("syntax", entry + exit_atoms + conditions)
            if mode == "disjunctive":
                add_candidates("disjunctive", restricted_disjunctions(entry, exit_atoms, budget))

        items = list(pool)
        if mode == "adaptive-linear":
            learner = StrengtheningSearch if strengthen else LinearIceSearch
            guide = (TemplateGuide(linear_templates, derived_offsets)
                     if derived_offsets or linear_templates != "plain" else None)
            router = StageRouter(stage_policy) if stage_policy != "sequential" else None
            ice = learner(items, entry, exit_atoms, max_disjunctions, loop, max_linear,
                          coefficient_bound, guide, router, ModularGuide(modular) if modular != "off" else None,
                          AffineGuide(affine) if affine != "off" and loop.syntax.updates else None,
                          phase_equalities, budget=budget, layered=layered, partial_atoms=partial_atoms)
        elif mode == "adaptive":
            ice = AdaptiveIceSearch(items, entry, exit_atoms, max_disjunctions, budget=budget)
        elif search == "ice":
            ice = IceSearch(items, budget=budget)
        if properties:
            properties.seed(ice, budget)
        use_masks = (guarded_linear and loop.bool_slots and len(loop.bool_slots) < len(loop.names)
                     and max_disjunctions > 0)
        if use_masks:
            from .guarded import GuardedSearch
            guard_basis = (entry + conditions + exit_atoms, exit_atoms)
            guarded = GuardedSearch(loop, guard_basis[0], budget, guard_basis[1])
        enumeration = (candidate for size in range(len(items) + 1)
                       for candidate in combinations(items, size))
        while rounds < max_rounds:
            source = None
            if ice is None:
                candidate = next(enumeration, None)
            else:
                if schedule:
                    schedule.before_selection()
                started = monotonic()
                try:
                    if use_masks:
                        candidate = guarded.select(ice.history, budget)
                        if candidate is None:
                            # Rebuild ordinary ICE with *all* recorded examples.
                            # This also restores the normal stage/trace handling.
                            use_masks = False
                            ice.rebuild(budget)
                    if not use_masks:
                        for generator in guides:
                            candidate = generator.probe(ice, budget)
                            if candidate is not None:
                                source = generator
                                break
                        else:
                            candidate = ice.select(budget)
                finally:
                    selection_ms += (monotonic() - started) * 1000
            if candidate is None:
                return result("candidate space exhausted")
            rounds += 1
            checks = obligations(loop, candidate)
            squares = (isinstance(source, QuadraticGuide) and isinstance(candidate[0], Trajectory)
                       and any(isinstance(p, SquareEquality) for cell in candidate[0].cells for p in cell))
            example = verify(loop, checks, budget, squares=squares)
            if schedule:
                schedule.remaining_ms()
            if example is None:
                if use_masks:
                    guarded.stats["guarded_proof"] = 1
                    guarded.stats["guarded_clauses"] = sum(isinstance(p, Disjunction) for p in candidate)
                if source is not None:
                    source.stats.update(proved=True, stop="verified")
                reason = ("guarded ICE verified all three conditions" if use_masks
                          else "all three verification conditions are unsatisfiable")
                return result(reason, candidate, checks)
            if schedule:
                continued = progress_per_fit and isinstance(ice, StrengtheningSearch) and bool(ice.base)
                schedule.observe(example, continued=continued)
            if ice is not None:
                if use_masks:
                    # During mask selection no optimizer constraints are read.
                    ice.history.append(example)
                else:
                    ice.refine(example)
                if interleave and interleave.after_refine(loop, tuple(ice.history), schedule):
                    return result("proof suspended after verified probe")
        return result("candidate round budget exhausted")
    except SearchStopped as stop:
        if recover_traces and isinstance(stop, TraceFound):
            started = monotonic()
            try:
                trace = certify(loop, stop.states, stop.source, budget)
            except (SearchStopped, ValueError) as error:
                return result(f"trace replay failed: {error}", replay_ms=(monotonic() - started) * 1000)
            return result("verified error trace", trace=trace, replay_ms=(monotonic() - started) * 1000)
        return result(schedule.stopped_reason(str(stop)) if schedule else str(stop))
