"""Verify a loop, export a concrete error trace, or independently replay one."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from time import monotonic

from . import bmc
from .acceleration import accelerated_bmc
from .graph import CounterexampleGraph
from .guided import STRATEGIES as GUIDANCE_MODES, guided_bmc
from .history import Snapshot
from .ice import Budget, SearchStopped
from .layers import EAGER_LIMIT, pool_size
from .model import load_loop
from .scheduling import POLICIES, Interleaver, proof_limit
from .synthesis import synthesize
from . import steady
from .trace import ACCEL_MODES, check_trace

GUIDES = ("piecewise", "periodic", "stride", "quadratic")
PAIR_PROFILES = ("boolean-pairs", "arithmetic-or")
PROTECTED = "reserved-or"
RELATION_MODEL = "relation-cert"
HEADROOM = "prefix-budget"
SHARED = "shared-budget"
ELASTIC = "elastic-refinement"
CACHED = "cached-certificate"
CACHED_REGIONS = "cached-regions"
INCREMENTAL_MASKS = "incremental-masks"
INCREMENTAL_LOCAL = "incremental-local"
INCREMENTAL_QUERIES = "incremental-queries"
ZONE = "zone-refine"
ZONE_PROFILES = ("zone-raw", "zone-pairs", "zone-deep", ZONE)
BALANCED = "balanced-chc"
DEEP = "deep-chc"
TRANSLATION = "translation-chc"
REUSE_PAIRS = "incremental-pairs"
FIRST_CONFLICT = "context-reuse"
FINITE_MOVES = "finite-moves"
QUADRATIC = "quadratic-chc"
PREFIX_FILTER = "prefix-filter"
FILTER_PROFILES = (PREFIX_FILTER,)
BATCH = "batch-context"
BATCH_PROFILES = (BATCH,)
PROGRESS_BUDGET = "progress-budget"
PROGRESS_PROFILES = (PROGRESS_BUDGET,)
SAMPLED = "sampled-hull"
INPUT_HULL = "input-hull"
RANK_HULL = "rank-hull"
LEAN_HULL = "lean-hull"
EARLY_HULL = "early-hull"
DELTA = "delta-context"
CONFLICT_CUTS = "conflict-cuts"
FLOW = "context-flow"
LOCAL_FLOW = "context-split"
AXIS_FLOW = "context-axis"
AFFINE_FLOW = "context-affine"
STEADY_FLOW = steady.PROFILE
PACED_FLOW = steady.PACED
PROBE_FLOW = steady.PROBE
HANDOFF_FLOW = steady.HANDOFF
MIXED_PROFILES = (FLOW, LOCAL_FLOW, AXIS_FLOW, AFFINE_FLOW, *steady.PROFILES)
SCHEDULED_HULL = (EARLY_HULL, DELTA, CONFLICT_CUTS, *MIXED_PROFILES)
SAMPLE_PROFILES = (SAMPLED, INPUT_HULL, RANK_HULL, LEAN_HULL, *SCHEDULED_HULL)
QUADRATIC_PROFILES = (QUADRATIC,*FILTER_PROFILES,*BATCH_PROFILES,*PROGRESS_PROFILES,*SAMPLE_PROFILES)
MOVE_PROFILES = (FINITE_MOVES,*QUADRATIC_PROFILES)
CONFLICT_PROFILES = (FIRST_CONFLICT,*MOVE_PROFILES)
PAIR_CACHE_PROFILES = (REUSE_PAIRS,*CONFLICT_PROFILES)
TRANSLATION_PROFILES = (TRANSLATION,*PAIR_CACHE_PROFILES)
DEEP_PROFILES = (DEEP,*TRANSLATION_PROFILES)
BALANCED_PROFILES = (BALANCED,*DEEP_PROFILES)
COMPONENTS = "component-summary"
QUERY_PROFILES = (INCREMENTAL_QUERIES, COMPONENTS, *BALANCED_PROFILES, *ZONE_PROFILES)
LOCAL_INCREMENTAL_PROFILES = (INCREMENTAL_LOCAL, *QUERY_PROFILES)
REGION_PROFILES = (CACHED_REGIONS, INCREMENTAL_MASKS, *LOCAL_INCREMENTAL_PROFILES)
ELASTIC_PROFILES = (ELASTIC, CACHED, *REGION_PROFILES)
RESERVED_PROFILES = (PROTECTED, RELATION_MODEL, HEADROOM, SHARED, *ELASTIC_PROFILES)
CONTEXT_PROFILES = ("multiguard-or", "progress-or", *RESERVED_PROFILES)
COMPACT_PROFILES = ("compact-or", *CONTEXT_PROFILES)
LOCAL_PROFILES = ("local-or", *COMPACT_PROFILES)
STABLE_PROFILES = ("stable-or", *LOCAL_PROFILES)
RANK_PROFILES = ("guarded-or", "ranked-or", *STABLE_PROFILES)
LOCATION_PROFILES = ("location-ice", "location-masks", *PAIR_PROFILES, *RANK_PROFILES)
ATOM_PROFILES = ("partial-atoms", "guarded-linear", *LOCATION_PROFILES)
PORTFOLIO = ("hybrid-pool", "probe-first", *ATOM_PROFILES)
CHC_PROFILES = ("independent-q", "layered", *PORTFOLIO)
LIVE_METHODS = POLICIES + GUIDES + CHC_PROFILES
STRATEGIES = GUIDANCE_MODES + ACCEL_MODES + LIVE_METHODS

BASE = "LoopInv"
RECOVER = "LoopInv (Trace Recovery)"
BMC = "Incremental BMC"
OPTIONS = dict(mode="adaptive-linear", strengthen=True, progress_per_fit=True, max_rounds=128,
               linear_limits_ms=(1000, 3000, 10000), linear_templates="both", derived_offsets=True,
               stage_policy="adaptive", property_candidates="both-fresh", modular="gcd-phase",
               affine="both", phase_equalities=True)


def summarize(loop, result) -> dict:
    invariant = getattr(result, "invariant", None)
    formula = "" if invariant is None else (" and ".join(c.display(loop.names) for c in invariant) or "True")
    trace = getattr(result, "trace", None)
    return dict(status=result.status, reason=result.reason, invariant=formula, trace=trace,
                rounds=getattr(result, "rounds", None), queries=sum(result.queries.values()),
                elapsed_ms=round(result.elapsed_ms, 3), replay_ms=round(getattr(result, "replay_ms", 0), 3),
                last_unsat=getattr(result, "last_unsat", None))


def _live_search(loop, strategy, timeout_ms, policy, enabled):
    """Select the initial language and budget a second pass on small inputs."""
    options = dict(OPTIONS, recover_traces=True, interleave=policy, **dict.fromkeys(enabled, True))
    hybrid = strategy in PORTFOLIO
    eager = hybrid and pool_size(loop) <= EAGER_LIMIT
    if strategy in CHC_PROFILES:
        options.update(independent_q=True, layered=strategy == "layered" or (hybrid and not eager))
    if strategy in ATOM_PROFILES:
        options.update(partial_atoms=True, guarded_linear=strategy != "partial-atoms")
    component_route = strategy in BALANCED_PROFILES and len(loop.relation_arities)>1
    limit = proof_limit(timeout_ms)
    if component_route:
        wide = ((strategy in PROGRESS_PROFILES and max(loop.relation_arities)>8)
                or (strategy in steady.PROFILES and steady.wide_graph(loop)))
        limit = min(limit,850 if wide else 1450)
    result = synthesize(loop, **options, timeout_ms=limit)
    if not eager or result.status != "UNKNOWN" or policy.winner:
        return result, False

    # An eager pass may stop on a fitting checkpoint or exhaust its language.
    # A fresh layered attempt can supply sums. Do not repeat property probes
    # or grant more rounds. A completed early prefix can buy one retry slice.
    left = max(0, int(limit - result.elapsed_ms + policy.paused*1000))
    rounds = options["max_rounds"] - result.rounds
    early = policy.early_event
    grant = 0
    if early and early["completed"]:
        # Preserve at least half the remaining wall time for trace completion.
        spare = max(0, int((policy.wall.deadline - monotonic())*500))
        grant = max(0, min(limit, spare) - left)
    if component_route:
        grant = min(grant,400)
    shared = policy.shared if strategy == SHARED else None
    if shared is not None and grant and rounds > 0:
        grant = shared.retry_ms(grant, left, early, monotonic(), multiple=len(loop.relation_arities)>1)
    if left + grant < 100 or rounds <= 0:
        if shared is not None:
            shared.finish("retry", 0)
        return result, False
    if grant:
        early["extra_ice_ms"] = grant
        left += grant
    options.update(layered=True, property_candidates="off", max_rounds=rounds)
    if options.get("guarded_linear"):
        # A fresh pass must not spend its grant replaying the same mask choices.
        options["guarded_linear"] = False
    paused = policy.paused
    retry = synthesize(loop, **options, timeout_ms=left)
    if shared is not None:
        # Interleaved probes are already excluded from the retry clock.
        active = retry.elapsed_ms/1000 - (policy.paused-paused)
        shared.finish("retry", active - (left-grant)/1000)
    retry.elapsed_ms += result.elapsed_ms
    retry.rounds += result.rounds
    retry.replay_ms += result.replay_ms
    for key, value in result.queries.items():
        retry.queries[key] += value
    retry.properties = result.properties
    retry.guard_basis = result.guard_basis
    retry.candidate_counts["fixed"] = result.candidate_counts["fixed"]
    retry.candidate_counts.update({k: v for k, v in result.candidate_counts.items()
                                   if k.startswith("guarded_")})
    retry.history = result.history + retry.history
    return retry, True


def run_guided(loop, strategy, *, timeout_ms=10000, max_depth=None, fallback=True, snapshot=None,
               provenance=None):
    """Return a decision and the exact history available when ICE stopped."""
    if (strategy not in STRATEGIES or timeout_ms <= 0 or
            (max_depth is not None and (type(max_depth) is not int or max_depth < 0))):
        raise ValueError("invalid strategy, depth or timeout")
    if strategy in LIVE_METHODS and (snapshot is not None or not fallback):
        raise ValueError("scheduling requires live ICE and the fallback portfolio")
    budget = Budget(timeout_ms)
    policy = (Interleaver(budget, timeout_ms, max_depth, elastic=strategy == "schedule")
              if strategy in LIVE_METHODS else None)
    if strategy == "probe-first" or strategy in ATOM_PROFILES:
        policy.enable_early(timeout_ms)
        if strategy in steady.PROFILES:
            policy.early_ms = steady.early_limit(loop, timeout_ms, policy.early_ms)
            policy.paced = strategy in steady.PACED_PREFIX and steady.wide_projection(loop)
        policy.deep = strategy in DEEP_PROFILES
        policy.long_probe = strategy in PROGRESS_PROFILES
        if strategy in RESERVED_PROFILES:
            policy.reserve_replay = True
            policy.prefix_budget = strategy == HEADROOM
    shared = None
    if strategy == SHARED:
        from .shared_budget import SharedBudget
        policy.shared = shared = SharedBudget(budget)
    first = None
    answer = None
    phase = "completion"
    # New profiles inherit the previous synthesis options and fixed ICE budget.
    enabled = GUIDES[:GUIDES.index(strategy)+1] if strategy in GUIDES else ()
    if strategy in CHC_PROFILES:
        enabled = GUIDES
    if snapshot is None:
        first, retried = _live_search(loop, strategy, timeout_ms, policy, enabled)
        snapshot = Snapshot.capture(loop, first.history)
        within_bound = first.trace is None or max_depth is None or first.trace["depth"] <= max_depth
        if policy and policy.winner:
            phase, answer = "probe", policy.winner
        elif first.status != "UNKNOWN" and within_bound:
            phase, answer = ("retry" if retried else "ice"), summarize(loop, first)
            answer.update(via="ice", graph=CounterexampleGraph(first.history).statistics(),
                          depth=first.trace["depth"] if first.trace else None)
    else:
        snapshot.validate(loop)
    early = policy.early_event if strategy == HEADROOM else None
    location = {}
    if answer is None and strategy in LOCATION_PROFILES:
        from .locations import attempt
        proof, location = attempt(loop, strategy != "location-ice", budget,
                                  stable=strategy in STABLE_PROFILES, local_or=strategy in LOCAL_PROFILES,
                                  adaptive=strategy == "progress-or", protected=strategy in RESERVED_PROFILES,
                                  relation_model=strategy in (RELATION_MODEL, HEADROOM, SHARED, *ELASTIC_PROFILES),
                                  early=early, shared=shared, extend=strategy in ELASTIC_PROFILES,
                                  incremental=strategy in (INCREMENTAL_MASKS, *LOCAL_INCREMENTAL_PROFILES),
                                  incremental_local=strategy in LOCAL_INCREMENTAL_PROFILES,
                                  incremental_queries=strategy in QUERY_PROFILES, summaries=strategy in (COMPONENTS,*BALANCED_PROFILES),
                                  balanced=strategy in BALANCED_PROFILES,
                                  translations=strategy in TRANSLATION_PROFILES,
                                  finite_moves=strategy in MOVE_PROFILES,
                                  quadratic=strategy in QUADRATIC_PROFILES,
                                  sampling=EARLY_HULL if strategy in SCHEDULED_HULL else strategy if strategy in SAMPLE_PROFILES else False,
                                  progress_budget=strategy in PROGRESS_PROFILES,
                                  goal_guided=strategy in steady.PROFILES and steady.wide_graph(loop))
        if proof is not None:
            reason, formula = proof
            phase = "location"
            answer = dict(status="PROVED", reason=reason, invariant=formula, via="ice",
                          graph=CounterexampleGraph(first.history).statistics(), depth=None,
                          trace=None, replay_ms=0.0)
    pairs = {}
    if answer is None and strategy in PAIR_PROFILES + RANK_PROFILES:
        from . import disjunctions
        ranked = strategy != "guarded-or" if strategy in RANK_PROFILES else None
        proof, pairs, new = disjunctions.attempt(loop, first, strategy != "boolean-pairs", budget,
                                                 ranked=ranked, stable=strategy in STABLE_PROFILES,
                                                 compact=strategy in COMPACT_PROFILES,
                                                 multiguard=strategy in CONTEXT_PROFILES,
                                                 adaptive=strategy == "progress-or",
                                                 protected=strategy in RESERVED_PROFILES,
                                                 early=early, shared=shared, extend=strategy in ELASTIC_PROFILES,
                                                 cache_certificate=strategy in (CACHED, *REGION_PROFILES),
                                                 cache_atoms=strategy in REGION_PROFILES, provenance=provenance,
                                                 refinement=strategy if strategy in ZONE_PROFILES else None,
                                                 deferred=strategy in BALANCED_PROFILES, lazy=strategy in DEEP_PROFILES,
                                                 reuse_pairs=strategy in PAIR_CACHE_PROFILES,
                                                 keep_conflict=strategy in CONFLICT_PROFILES,
                                                 progress_budget=strategy in PROGRESS_PROFILES,
                                                 mixed=strategy if strategy in MIXED_PROFILES else None,
                                                 restart_mode=("conflict" if strategy == CONFLICT_CUTS else
                                                               "delta" if strategy == DELTA else
                                                               "batch" if strategy in BATCH_PROFILES else
                                                               "prefix" if strategy in FILTER_PROFILES else "zone-deep"))
        if new:
            snapshot = Snapshot(snapshot.program_sha256, snapshot.variables, snapshot.examples + new)
        if proof is not None:
            reason, formula = proof
            phase = "pairs"
            answer = dict(status="PROVED", reason=reason, invariant=formula, via="ice",
                          graph=CounterexampleGraph(snapshot.examples).statistics(), depth=None,
                          trace=None, replay_ms=0.0)
    if answer is None:
        mode = "accelerate" if policy else strategy
        complete = accelerated_bmc if mode in ACCEL_MODES else guided_bmc
        extra = dict(prefix_search=policy.prefix_search) if strategy in DEEP_PROFILES else {}
        answer = complete(loop, snapshot, mode, max_depth=max_depth, fallback=fallback, budget=budget, **extra)

    events = policy.events if policy else []
    if policy and policy.early_event:
        events = [policy.early_event, *events]
        if policy.early_event["via"] == "bmc":
            phase = ("deep-bmc" if policy.early_event["reason"] == "verified long error trace"
                     else "early-bmc")
            answer["via"] = "bmc"
    if strategy in PORTFOLIO:
        answer.update(pool_policy="eager" if pool_size(loop) <= EAGER_LIMIT else "layered",
                      layered_retry=retried)
    for name in enabled:
        answer[name] = getattr(first, name)
    if strategy in CHC_PROFILES:
        answer.update(property_hit=(first.properties or {}).get("hit", ""),
                      initial_fixed=first.candidate_counts["fixed"],
                      added_pairs=first.candidate_counts.get("pairs", 0))
    if strategy in ATOM_PROFILES:
        answer["atom_stats"] = {k: n for k, n in first.candidate_counts.items()
                                if k.startswith(("partial_", "guarded_"))}
    ice_queries = sum(first.queries.values()) if first else 0
    if strategy in LOCATION_PROFILES:
        answer["location_stats"] = location
        ice_queries += location.get("queries", 0)
    if strategy in PAIR_PROFILES + RANK_PROFILES:
        answer["pair_stats"] = pairs
        ice_queries += pairs.get("queries", 0)
    probe_queries = sum(e["queries"] for e in events)
    search_queries = sum(budget.queries.values())
    paused_ms = policy.paused*1000 if policy else 0
    replay_ms = (first.replay_ms if first else 0) + sum(e["replay_ms"] for e in events)
    if phase == "completion":
        replay_ms += answer["replay_ms"]
    answer.update(strategy=strategy, phase=phase, events=events, invariant=answer.get("invariant", ""),
                  extra_ice_ms=sum(e["extra_ice_ms"] for e in events),
                  ice_ms=round(first.elapsed_ms-paused_ms, 3) if first else 0,
                  ice_queries=ice_queries, ice_reason=first.reason if first else "provided snapshot",
                  rounds=first.rounds if first else 0, samples=len(snapshot.examples),
                  probe_ms=round(paused_ms, 3), probe_queries=probe_queries,
                  search_ms=answer["elapsed_ms"] if phase == "completion" else 0,
                  search_queries=search_queries, queries=ice_queries+probe_queries+search_queries,
                  replay_ms=round(replay_ms, 3))
    if location:
        answer["ice_ms"] = round(answer["ice_ms"] + location["elapsed_ms"], 3)
        answer["rounds"] += location["backward_rounds"] + location["mask_rounds"]
        answer["samples"] += location["mask_samples"]
        if phase == "location":
            answer["ice_reason"] = reason
    if pairs:
        answer["ice_ms"] = round(answer["ice_ms"] + pairs["elapsed_ms"], 3)
        answer["rounds"] += pairs["rounds"]
        if phase == "pairs":
            answer["ice_reason"] = reason
    if shared is not None:
        answer["shared_budget"] = shared.report()
    end = monotonic()
    answer["elapsed_ms"] = round((end-budget.started)*1000, 3)
    if end > budget.deadline and answer["status"] != "UNKNOWN":
        answer.update(status="UNKNOWN", reason="time budget exhausted", via="none",
                      trace=None, invariant="", depth=None)
    return answer, snapshot


def solve(loop, method=RECOVER, *, timeout_ms=10000, max_depth=None):
    if method in STRATEGIES:
        return run_guided(loop, method, timeout_ms=timeout_ms, max_depth=max_depth)[0]
    if method == BMC:
        result = bmc.check(loop, max_depth=100 if max_depth is None else max_depth, timeout_ms=timeout_ms)
    elif method in (BASE, RECOVER):
        result = synthesize(loop, **OPTIONS, timeout_ms=timeout_ms, recover_traces=method == RECOVER)
    else:
        raise ValueError(f"unknown method: {method}")
    return summarize(loop, result)


def _verify_loop(loop, args, *, program=None, budget=None):
    timeout_ms = budget.remaining_ms() if budget else args.timeout_ms
    if args.check_trace:
        trace = json.loads(args.check_trace.read_text(encoding="utf-8"))
        if program:
            program.check_trace(trace, budget)
        else:
            check_trace(loop, trace, Budget(timeout_ms))
        return dict(status="VIOLATED", reason="verified error trace", depth=trace["depth"])
    if args.method not in STRATEGIES:
        method = {"recover": RECOVER, "bmc": BMC, "proof": BASE}[args.method]
        return solve(loop, method, timeout_ms=timeout_ms, max_depth=args.max_depth)
    snapshot = None
    if args.snapshot_in:
        data = json.loads(args.snapshot_in.read_text(encoding="utf-8"))
        snapshot = Snapshot.load(loop, data, args.history_limit)
    output, snapshot = run_guided(loop, args.method, timeout_ms=timeout_ms,
                                  max_depth=args.max_depth, fallback=not args.no_fallback,
                                  snapshot=snapshot)
    if args.snapshot_out:
        args.snapshot_out.write_text(json.dumps(snapshot.export()) + "\n", encoding="utf-8")
    return output


def _verify_chc(args):
    from .chc import UnsupportedCHC, load_chc

    budget = Budget(args.timeout_ms)
    metadata = {}
    try:
        program = load_chc(args.input, budget=budget)
        metadata = program.describe()
        metadata["import_ms"] = round((monotonic() - budget.started) * 1000, 3)
        output = _verify_loop(program.loop, args, program=program, budget=budget)
        if output["status"] == "PROVED":
            program.check_invariant(output["invariant"], budget)
            metadata["checked_rules"] = len(program.rules)
        elif output["status"] == "VIOLATED" and not args.check_trace:
            program.check_trace(output["trace"], budget)
        budget.remaining_ms()
    except UnsupportedCHC as exc:
        output = dict(status="UNSUPPORTED", reason=str(exc))
    except SearchStopped as exc:
        output = dict(status="UNKNOWN", reason=str(exc))
    metadata["queries"] = sum(budget.queries.values())
    output["chc_status"] = {"PROVED": "sat", "VIOLATED": "unsat"}.get(output["status"], "unknown")
    output["chc"] = metadata
    output["total_ms"] = round((monotonic() - budget.started) * 1000, 3)
    return output


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", type=Path, help="loop JSON or SMT-LIB HORN (.smt2 or .chc)")
    parser.add_argument("--timeout-ms", type=int, default=10000)
    parser.add_argument("--max-depth", type=int, help="inclusive full trace bound (BMC default 100)")
    action = parser.add_mutually_exclusive_group()
    action.add_argument("--method", choices=("recover", "bmc", "proof", *STRATEGIES), default="recover")
    action.add_argument("--check-trace", type=Path)
    parser.add_argument("--trace-out", type=Path, help="write only a verified error certificate")
    parser.add_argument("--snapshot-out", type=Path, help="export ICE history before guidance")
    parser.add_argument("--snapshot-in", type=Path, help="use a recorded history instead of running ICE")
    parser.add_argument("--history-limit", type=int, help="read only this many examples from --snapshot-in")
    parser.add_argument("--no-fallback", action="store_true", help="measure only the guided component")
    args = parser.parse_args(argv)
    if args.timeout_ms <= 0 or (args.max_depth is not None and args.max_depth < 0):
        parser.error("invalid timeout or depth")
    if args.history_limit is not None and (not args.snapshot_in or args.history_limit < 0):
        parser.error("use --history-limit with --snapshot-in and a nonnegative count")
    if (args.snapshot_in or args.snapshot_out or args.no_fallback) and args.method not in STRATEGIES:
        parser.error("snapshot and fallback options require a guidance strategy")
    paths = [p.resolve() for p in (args.input, args.trace_out, args.snapshot_in, args.snapshot_out) if p]
    if len(paths) != len(set(paths)) or (args.check_trace and args.trace_out):
        parser.error("choose separate input and output paths")
    try:
        if args.input.suffix.lower() in (".smt2", ".chc"):
            output = _verify_chc(args)
        else:
            output = _verify_loop(load_loop(args.input), args)
        if args.trace_out and output.get("trace") is not None:
            args.trace_out.write_text(json.dumps(output["trace"], indent=2) + "\n", encoding="utf-8")
    except (ValueError, OSError, SearchStopped) as exc:
        parser.error(str(exc))
    print(json.dumps(output, indent=2))


if __name__ == "__main__":
    main()
