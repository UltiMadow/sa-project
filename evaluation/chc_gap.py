"""Development-only ICE-DT gap probes. Each timed job uses a fresh interpreter."""

from __future__ import annotations

import argparse
import csv
import json
import subprocess
import sys
import tempfile
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from functools import partial, wraps
from pathlib import Path
from time import monotonic

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "build/chc26/ice-gap"
ARCHIVE = ROOT / "benchmarks/chc26/ice-gap"
MODES = ("original", "unary", "extended", "post")
TIMERS = ("fixed", "setup", "select", "refine", "vc", "probe")
FIELDS = ("sha256", "mode", "status", "elapsed_ms", "import_ms", "cap_ms", "ice_ms",
          *(key + "_ms" for key in TIMERS), "objective_ms", "fallback_ms", "fixed_count", "pool", "ready",
          "rounds", "samples", "selections", "linear_started", "verified", "stop", "reason", "certificate")


def select_gap(table):
    return sorted(h for h, g in table.items()
                  if g["ice-dt"]["status"] == "PROVED" and g["quadratic"]["status"] != "PROVED")


def unary_predicates(loop, budget):
    """The exact prefix of fixed_predicates preceding the pairwise differences."""
    from loopinv.ice import Predicate
    n = len(loop.names)
    result = [Predicate((0,) * n, -1)]
    for sign in (1, -1):
        for i in range(n):
            budget.remaining_ms()
            axis = tuple(sign * int(i == j) for j in range(n))
            result.extend(Predicate(axis, c) for c in loop.constants)
    return result


def timed(owner, name, key, stats):
    """Time disjoint entry points. No per-atom profiling or per-SMT-call logging."""
    original = getattr(owner, name)

    @wraps(original)
    def measure(*args, **kwargs):
        if key == "setup":
            stats["pool"] = len(args[1])
        start = monotonic()
        try:
            result = original(*args, **kwargs)
            if key == "setup":
                stats["ready"] = 1
            return result
        except Exception:
            stats["stop"] = key
            raise
        finally:
            stats[key + "_ms"] += 1000 * (monotonic() - start)

    setattr(owner, name, measure)


def emit(**values):
    print(json.dumps(values, separators=(",", ":")), flush=True)


def profile(program, mode, remaining):
    from loopinv import synthesis as syn, verify
    from loopinv.ice import Budget, IceSearch
    from loopinv.scheduling import Interleaver
    from loopinv.strengthen import StrengtheningSearch

    stats = dict.fromkeys((key + "_ms" for key in TIMERS), 0.0)
    stats.update(ready=0, pool=0, stop="", objective_ms=0.0)
    # A nested counter inside setup. Later optimizer rebuilds belong to search.
    reset = IceSearch.reset_optimizer

    def track_objective(ice):
        start = monotonic()
        try:
            return reset(ice)
        finally:
            if not stats["ready"]:
                stats["objective_ms"] += 1000 * (monotonic()-start)

    IceSearch.reset_optimizer = track_objective
    if mode == "unary":
        syn.fixed_predicates = unary_predicates
    if mode == "extended":
        verify.proof_limit = lambda ms: min(8000, ms)
    for owner, name, key in (
            (syn, "fixed_predicates", "fixed"), (StrengtheningSearch, "__init__", "setup"),
            (StrengtheningSearch, "select", "select"), (StrengtheningSearch, "refine", "refine"),
            (syn, "obligations", "vc"), (syn, "verify", "vc"),
            (Interleaver, "after_refine", "probe")):
        timed(owner, name, key, stats)
    synthesize = verify.synthesize
    fallback = verify.accelerated_bmc

    def observe(*args, **kwargs):
        result = synthesize(*args, **kwargs)
        record = {k: round(v, 3) if isinstance(v, float) else v for k, v in stats.items()}
        record.update(ice_ms=round(result.elapsed_ms, 3), rounds=result.rounds,
                      fixed_count=result.candidate_counts["fixed"], samples=len(result.history),
                      selections=result.queries["selection"], reason=result.reason,
                      linear_started=int(bool(result.schedule and result.schedule.get("entered"))))
        emit(**record)
        return result

    def on_fallback(*args, **kwargs):
        # The frozen completion path can only refute. For the two proof-only
        # ablations stop here. In the original run let it use the remaining time.
        if mode != "original":
            raise EndProof
        emit(fallback_start=monotonic())
        return fallback(*args, **kwargs)

    class EndProof(Exception):
        pass

    verify.synthesize = observe
    verify.accelerated_bmc = on_fallback
    emit(cap_ms=verify.proof_limit(remaining))
    try:
        result = verify.solve(program.loop, "quadratic", timeout_ms=remaining)
    except EndProof:
        emit(status="UNKNOWN")
        return
    if result["status"] == "PROVED":
        program.check_invariant(result["invariant"], Budget(remaining))
        emit(status="PROVED", certificate=result["invariant"], verified=1)
    elif result["status"] == "VIOLATED":
        raise ValueError("unexpected refutation of an ICE-DT proof")
    else:
        emit(status="UNKNOWN")


def worker(mode, package, path):
    sys.path.insert(0, str(package.parent))
    from loopinv import chc, ice, verify
    if Path(verify.__file__).parent != package:
        raise RuntimeError("wrong solver package")
    wall = ice.Budget(10000)
    p = chc.load_chc(path, budget=wall)
    emit(import_ms=round((monotonic() - wall.started)*1000, 3))
    if mode == "post":
        test_post(p)
    else:
        profile(p, mode, wall.remaining_ms())


def run_one(task, *, package, limit_ms, memory):
    digest, data, mode = task
    with tempfile.TemporaryDirectory(prefix="ice-gap-") as tmp:
        path = Path(tmp) / "input.smt2"
        path.write_bytes(data)
        cmd = ["prlimit", "--core=0", f"--as={memory}", "--", sys.executable, "-I", "-B",
               Path(__file__).resolve(), "--worker", mode, package, path]
        start = monotonic()
        try:
            r = subprocess.run(cmd, capture_output=True, cwd=tmp, timeout=limit_ms / 1000)
            elapsed = 1000 * (monotonic()-start)
            output, code = r.stdout, r.returncode
            diagnostic = " ".join(r.stderr.decode(errors="replace").split())[-160:]
        except subprocess.TimeoutExpired as exc:
            elapsed, output, code = limit_ms, exc.stdout or b"", None
    row = dict(sha256=digest, mode=mode, elapsed_ms=round(min(limit_ms, elapsed), 3))
    for line in output.splitlines():
        if line.endswith(b"}"):
            row.update(json.loads(line))
    if "fallback_start" in row:
        row["fallback_ms"] = round(max(0, row["elapsed_ms"] - 1000*(row.pop("fallback_start")-start)), 3)
    if code is None or elapsed > limit_ms:
        row.update(status="TIMEOUT", certificate="", verified=0)
    elif code:
        row.update(status="ERROR", reason=f"exit {code} {diagnostic}".replace(str(ROOT), "<project>"))
    if "status" not in row:
        raise ValueError("missing diagnostic status")
    return row


def check_post(program, budget):
    """Specialize the native postcondition on each original Horn atom."""
    import z3
    from loopinv.chc import _encode

    def at(atom):
        values = map(_encode, program.layout.vector(atom))
        return z3.substitute(program.loop.postcondition, *zip(program.loop.state, values, strict=True))

    for rule in program.rules:
        solver = z3.Solver()
        solver.add(rule.condition)
        if rule.source is not None:
            solver.add(at(rule.source))
        if rule.target is not None:
            solver.add(z3.Not(at(rule.target)))
        if budget.check(solver, "verification") != z3.unsat:
            raise ValueError(f"native Q violates original rule {rule.index}")


def test_post(program):
    """Diagnostic Q probe. No access to a tree, label, digest or prior solver result."""
    from loopinv import synthesis as syn
    from loopinv.ice import Budget, SearchStopped
    from loopinv.properties import PropertyCandidate
    from loopinv.scheduling import ICE_CAP_MS
    budget = Budget(ICE_CAP_MS)
    loop = program.loop
    try:
        candidate = (PropertyCandidate(loop, "Q"),)
        failure = syn.verify(loop, syn.obligations(loop, candidate), budget)
        budget.remaining_ms()
    except SearchStopped as exc:
        emit(cap_ms=ICE_CAP_MS, status="UNKNOWN", reason=str(exc))
        return
    elapsed = round((monotonic()-budget.started)*1000, 3)
    if failure:
        emit(cap_ms=ICE_CAP_MS, ice_ms=elapsed, status="UNKNOWN", reason=failure.phase)
        return
    check_post(program, Budget(10000))
    emit(cap_ms=ICE_CAP_MS, ice_ms=elapsed, status="PROVED", verified=1,
         certificate="@native-Q", reason="validated original rules")


def cohort():
    from . import chc_report as report, chc26
    config, meta, table = report.load(report.ARCHIVE)
    report.audit(report.ARCHIVE)
    gap = select_gap(table)
    if len(gap) != 109 or any(table[h]["quadratic"]["status"] != "TIMEOUT" for h in gap):
        raise ValueError("unexpected baseline difference")
    chosen = set(gap)
    inputs = {h: raw for h, raw in chc26.load_dev() if h in chosen}
    if sorted(inputs) != gap:
        raise ValueError("development data changed")
    return config, inputs, meta, table


def run(folder, workers):
    from . import pinned, chc_baseline as base, chc_report
    config, inputs, _, _ = cohort()
    folder.mkdir(exist_ok=True, parents=True)
    manifest = dict(solver_sha256=base.SOURCE, commit=base.COMMIT, workers=workers,
                    memory=base.LIMIT_AS, timeout_ms=base.LIMIT_MS, modes=list(MODES),
                    baseline_sha256=base.sha(chc_report.ARCHIVE/"results.csv"),
                    runner_sha256=base.sha(Path(__file__)))
    if workers <= 0 or workers > config["cpus"]:
        raise ValueError("invalid worker count")
    with (folder/"config.json").open("x") as f:
        json.dump(manifest, f, indent=2)
        f.write("\n")
    with pinned.package(commit=base.COMMIT, source_sha256=base.SOURCE) as package:
        runner = partial(run_one, package=package, limit_ms=base.LIMIT_MS, memory=base.LIMIT_AS)
        with (folder/"probes.csv").open("x", newline="") as out, ThreadPoolExecutor(workers) as pool:
            writer = csv.DictWriter(out, FIELDS, lineterminator="\n")
            writer.writeheader()
            for mode in MODES:
                tasks = [(h, inputs[h], mode) for h in sorted(inputs)]
                counts = Counter()
                for result in pool.map(runner, tasks):
                    counts[result["status"]] += 1
                    writer.writerow(result)
                    out.flush()
                print(mode, dict(counts), flush=True)


if __name__ == "__main__":
    if sys.argv[1:2] == ["--worker"]:
        worker(sys.argv[2], Path(sys.argv[3]), Path(sys.argv[4]))
    else:
        parser = argparse.ArgumentParser(description=__doc__)
        parser.add_argument("--output", type=Path, default=OUT)
        parser.add_argument("--workers", type=int, default=14)
        args = parser.parse_args()
        run(args.output, args.workers)
