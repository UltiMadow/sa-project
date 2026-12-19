"""Diagnostic child for a pinned E5. Writes phase records before the outer deadline."""

from collections import Counter
import json
from pathlib import Path
import sys
from time import monotonic


def emit(event, **detail):
    print(json.dumps({"event": event, **detail}, separators=(",", ":")), flush=True)


def trace_depth(bmc, origin):
    """Only unrestricted incremental searches have consecutive depth semantics."""
    search, probe = bmc.Unrolling.search, bmc.Unrolling.probe
    active = {}
    counts = Counter()

    def watch(self, bound, *args, **kwargs):
        counts["search"] += 1
        n = counts["search"]
        active[id(self)] = n
        emit("search", n=n, bound=bound, start_ms=round(1000*(monotonic()-origin), 3))
        try:
            return search(self, bound, *args, **kwargs)
        finally:
            del active[id(self)]

    def observe(self, *args, **kwargs):
        start = monotonic()
        value = probe(self, *args, **kwargs)
        if id(self) in active and kwargs.get("target") is None:
            emit("probe", n=active[id(self)], depth=len(self.states)-1,
                 at_ms=round(1000*(monotonic()-origin), 3),
                 query_ms=round(1000*(monotonic()-start), 3), found=value is not None)
        return value

    bmc.Unrolling.search, bmc.Unrolling.probe = watch, observe


def region_samples(contexts, loop):
    """Retain admitted samples only as abstract support, never global positives."""
    admit, witness, attempt = contexts.Regions.admit, contexts.witness, contexts.attempt
    seen = []
    last = {}

    def append(self, point):
        changed = admit(self, point)
        last["bank"] = self
        seen.append(tuple(point))
        return changed

    def check(*args, **kwargs):
        last["model"] = witness(*args, **kwargs)
        return last["model"]

    def region(loop, history, parent, stats, **kwargs):
        result = attempt(loop, history, parent, stats, **kwargs)
        bank = last.get("bank")
        stop = stats.get("stop")
        if bank and stop in ("unsafe abstraction", "negative included"):
            if stop == "unsafe abstraction":
                # At this exit the last successful call was the bad-state check.
                bad = tuple(contexts.state_values(last["model"], loop.state))
            else:
                bad = next(e.state for e in history if e.phase == "exit" and bank.includes(e.state))
            points = sorted(set(p for p in seen if bank.key(p) == bank.key(bad)))
            if not points or not bank.includes(bad):
                raise ValueError("bad state not covered by this context")
            emit("collision", chosen=bank.bits, boolean=loop.bool_slots, cuts=bank.cuts,
                 axes=bank.axes, bad=bad, points=points)
        emit("context", stats=stats)
        return result

    contexts.Regions.admit = append
    contexts.witness, contexts.attempt = check, region


def hook(program, mode, origin):
    from loopinv import contexts, disjunctions as pairs, locations, verify, ice
    from loopinv import local_or, incremental_local, scheduling, bmc
    if mode == "time":
        # Existing controlled experiment changes three stage deadlines, not the wall.
        import chc_reserve_gap
        chc_reserve_gap.configure("time", locations, pairs, contexts)
    if mode in ("depth", "error"):
        trace_depth(bmc, origin)
    region_samples(contexts, program.loop)
    times = Counter()
    outcomes = {}
    stage = ["first"]
    old_check = ice.Budget.check

    def check(self, *args, **kwargs):
        t = monotonic()
        try:
            return old_check(self, *args, **kwargs)
        finally:
            times[stage[-1]+"_smt"] += monotonic()-t

    ice.Budget.check = check

    def measure(owner, name, label, phase=False):
        fn = getattr(owner, name)

        def wrapper(*args, **kwargs):
            start = monotonic()
            if phase:
                stage.append(label)
            try:
                return fn(*args, **kwargs)
            finally:
                if phase:
                    stage.pop()
                times[label] += monotonic()-start

        setattr(owner, name, wrapper)

    def observe(owner, prefix):
        choose, close = owner.select, owner.close

        def viable(self):
            ok = close(self)
            outcomes[prefix] = "feasible" if ok else "conflict"
            return ok

        def select(self, *args, **kwargs):
            outcomes[prefix] = "started"
            answer = choose(self, *args, **kwargs)
            if answer is not None:
                outcomes[prefix] = "selected"
            elif outcomes[prefix] == "feasible":
                outcomes[prefix] = "choice"
            return answer

        owner.close, owner.select = viable, select
        measure(owner, "select", prefix+"_select")

    observe(pairs.Separators, "pair")
    observe(incremental_local.IncrementalLocal, "local")
    measure(locations.Graph, "certificate", "certificate")
    measure(locations.Graph, "compress", "compression")
    measure(locations.Graph, "backward", "backward")
    measure(locations.LocationMasks, "select", "mask_select")
    measure(locations, "violation", "edge_query")
    measure(local_or, "select_local", "local_total")
    measure(pairs.GuardedSearch, "select", "guard_select")
    measure(contexts, "attempt", "context", True)
    measure(scheduling.Interleaver, "before_pool", "early", True)
    measure(locations, "attempt", "location", True)
    measure(pairs, "attempt", "disjunction", True)
    synth, location, pair, fallback = verify.synthesize, locations.attempt, pairs.attempt, verify.accelerated_bmc
    cert = locations.Graph.certificate

    def candidate(*args, **kwargs):
        r = synth(*args, **kwargs)
        emit("ice", reason=r.reason, rounds=r.rounds, samples=len(r.history),
             ms=round(r.elapsed_ms, 3), select_ms=round(r.selection_ms, 3))
        return r

    def certificate(*args, **kwargs):
        try:
            return cert(*args, **kwargs)
        except Exception as exc:
            emit("certificate-error", cause=str(exc)[:120])
            raise

    def loc(*args, **kwargs):
        proof, stats = location(*args, **kwargs)
        if stats:
            emit("location", stats=stats, last=outcomes.get("local"))
        return proof, stats

    def sep(*args, **kwargs):
        proof, stats, extra = pair(*args, **kwargs)
        if stats:
            emit("pairs", stats=stats, last=outcomes.get("pair"), added=len(extra))
        return proof, stats, extra

    def dump():
        emit("cost", times={k:round(v*1000, 3) for k,v in times.items()})

    def tail(*args, **kwargs):
        dump()
        emit("tail", at_ms=round((monotonic()-origin)*1000, 3))
        return fallback(*args, **kwargs)

    locations.Graph.certificate = certificate
    verify.synthesize, locations.attempt, pairs.attempt = candidate, loc, sep
    verify.accelerated_bmc = tail
    return dump


def worker(package, path, limit, mode):
    sys.path[:0] = [str(package.parent), str(Path(__file__).resolve().parent)]
    from loopinv import chc, ice, verify, bmc
    if Path(verify.__file__).parent != package:
        raise ValueError("wrong snapshot")
    wall = ice.Budget(limit)
    try:
        program = chc.load_chc(path, budget=wall)
        loop = program.loop
        emit("loaded", at_ms=round(1000*(monotonic()-wall.started), 3),
             bits=len(loop.bool_slots), relations=len(loop.relation_arities),
             slots=len(loop.state), clauses=len(program.rules))
        if mode == "bmc":
            trace_depth(bmc, wall.started)
            result = bmc.check(loop, sys.maxsize, wall.remaining_ms())
            answer = dict(status=result.status, reason=result.reason, trace=result.trace, phase="bmc")
        else:
            dump = hook(program, mode, wall.started)
            answer = verify.solve(loop, verify.INCREMENTAL_QUERIES, timeout_ms=wall.remaining_ms())
            if answer["status"] == "PROVED":
                dump()
        status = answer["status"]
        cert = ""
        if status == "PROVED":
            cert = answer["invariant"]
            program.check_invariant(cert, wall)
        if status == "VIOLATED":
            cert = answer["trace"]
            program.check_trace(cert, wall)
        wall.remaining_ms()
        emit("end", status=status, phase=answer.get("phase"), reason=answer["reason"], certificate=cert)
    except ice.SearchStopped as exc:
        emit("end", status="UNKNOWN", reason=str(exc))


if __name__ == "__main__":
    worker(Path(sys.argv[1]), Path(sys.argv[2]), int(sys.argv[3]), sys.argv[4])
