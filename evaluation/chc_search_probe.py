"""Event stream for frozen relation-cert. Runs once per isolated development process."""

import json
from pathlib import Path
import sys
from time import monotonic, process_time


def emit(**event):
    print(json.dumps(event, separators=(",", ":")), flush=True)


def install(prefix):
    from loopinv import contexts, locations, ranked, verify, local_or, reserve
    start, cpu = monotonic(), process_time()

    def log(stage, **data):
        emit(stage=stage, ms=round(1000*(monotonic()-start), 2),
             cpu=round(1000*(process_time()-cpu), 2), **data)

    def examples(history):
        return [(e.phase, e.state, e.next_state) for e in history]

    solve = verify.synthesize

    def first(loop, **kwargs):
        if prefix:
            # Diagnostic intervention for the single layered pass, no time increase.
            if not kwargs["layered"]:
                raise ValueError("expected a layered search")
            kwargs["max_rounds"] = prefix
        result = solve(loop, **kwargs)
        log("ice", rounds=result.rounds, queries=sum(result.queries.values()),
            stop=result.reason, history=examples(result.history), layered=kwargs["layered"],
            early=kwargs["interleave"].early_event, pulses=kwargs["interleave"].events)
        return result
    verify.synthesize = first

    back = locations.Graph.backward

    def backward(graph, budget, stats):
        try:
            return back(graph, budget, stats)
        finally:
            log("backward", rounds=stats["backward_rounds"], live=list(graph.live),
                edges=[(i, j, e.hash()) for (i, j), e in graph.edges.items()], left=remaining(budget))
    locations.Graph.backward = backward

    data = []
    local = False
    violation = locations.violation

    def witness(graph, inv, budget, *, goals=True):
        sample = violation(graph, inv, budget, goals=goals)
        data.append(["or" if local else ("mask" if goals else "affine"),
                     [e.hash() for e in inv.values()], sample, remaining(budget)])
        return sample
    locations.violation = witness
    select = local_or.select_local

    def switch(learner, budget, stats):
        nonlocal local
        if not local:
            log("switch", round=stats["mask_rounds"], left=remaining(budget))
        local = True
        return select(learner, budget, stats)
    local_or.select_local = switch

    certificate = locations.Graph.certificate

    def check(graph, inv, budget, **kw):
        log("certificate", left=remaining(budget))
        return certificate(graph, inv, budget, **kw)
    locations.Graph.certificate = check
    loc = locations.attempt

    def location(*args, **kw):
        proof, stats = loc(*args, **kw)
        if stats:
            log("locations", stats=stats, steps=data)
        return proof, stats
    locations.attempt = location

    focus = ranked.attempt

    def ranking(loop, history, rank, parent, stats):
        result = focus(loop, history, rank, parent, stats)
        log("ranked", stats=stats, parent_left=remaining(parent))
        return result
    ranked.attempt = ranking

    seed = contexts.Regions.seed
    formulas = contexts.Regions.formulas
    values = contexts.state_values
    steps = []

    def initialize(regions, history, budget):
        ok = seed(regions, history, budget)
        log("seed", history=examples(history), bits=regions.bits, cuts=regions.cuts,
            levels=list(regions.levels.items()), left=remaining(budget))
        return ok

    def hypothesis(regions, budget):
        pair = formulas(regions, budget)
        steps.append([pair[0].hash(), len(regions.levels), None, remaining(budget)])
        return pair

    def point(model, state):
        result = values(model, state)
        steps[-1][2] = result
        return result
    contexts.Regions.seed = initialize
    contexts.Regions.formulas = hypothesis
    contexts.state_values = point
    attempt = contexts.attempt

    def region(loop, history, parent, stats, **kw):
        result = attempt(loop, history, parent, stats, **kw)
        log("contexts", stats=stats, steps=steps, parent_left=remaining(parent))
        return result
    contexts.attempt = region

    record = reserve.ReservedRefinement.record

    def checkpoint(self, witness, rounds, cap):
        end = self.budget.deadline
        go = record(self, witness, rounds, cap)
        if end != self.budget.deadline or not go:
            log("budget", round=rounds, cap=cap, more=go, left=remaining(self.budget),
                gain=round(1000*(self.budget.deadline-end), 2),
                recent=sum(fresh for fresh, _ in self.recent))
        return go
    reserve.ReservedRefinement.record = checkpoint

    from loopinv import disjunctions
    pairs = disjunctions.attempt

    def disjunction(*args, **kw):
        result, stats, new = pairs(*args, **kw)
        if stats:
            log("pairs", stats=stats, added=len(new))
        return result, stats, new
    disjunctions.attempt = disjunction

    bmc = verify.accelerated_bmc

    def fallback(*args, **kwargs):
        log("fallback", left=remaining(kwargs["budget"]))
        return bmc(*args, **kwargs)
    verify.accelerated_bmc = fallback


def remaining(budget):
    return round(1000*(budget.deadline-monotonic()), 2)


def main(package, path, ms, prefix):
    sys.path[:0] = [str(package.parent), str(Path(__file__).resolve().parent)]
    import chc_layers
    install(prefix)
    emit(answer=chc_layers.worker("relation-cert", package, path, ms))


if __name__ == "__main__":
    main(Path(sys.argv[1]), Path(sys.argv[2]), int(sys.argv[3]), int(sys.argv[4]))
