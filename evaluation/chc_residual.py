"""Profile the frozen location-masks pipeline on the residual development gap."""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import tempfile
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from functools import partial
from pathlib import Path
from time import monotonic

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "build/chc26/residual"
ARCHIVE = ROOT / "benchmarks/chc26/residual"
COMMIT = "d7ec3c99debc41e6d0a68721a4a23d10b8dc678a"
SOURCE = "5f2c623d696981dd35c781bc4142fdbe0e85961d326ddff08893bfeaba93e9ce"
MODES = ("profile", "long")
METHOD = "location-masks"


def cohort():
    from . import chc_locations_report as ref, chc_native_gap as native
    settings, info, data = ref.load(ref.run.ARCHIVE)
    if settings[METHOD]["solver_sha256"] != SOURCE:
        raise ValueError("wrong E snapshot")
    main = data[METHOD]
    _, _, table = ref.old.load(ref.old.ARCHIVE)
    gap = native.select_gap(main, table)
    expected = {h: r["prior_gap"] for h, r in info.items() if r["prior_gap"] and main[h]["status"] != "PROVED"}
    shapes = Counter(info[h]["shape"] for h in gap)
    if gap != expected or shapes != dict(mixed=97, multi=30, integer=14):
        raise ValueError("development cohort changed")
    return gap, info, main, table


def emit(**values):
    print(json.dumps(values, separators=(",", ":")), flush=True)


def profile(program, mode, wall):
    from chc_gap import timed
    from loopinv import synthesis as syn, verify, guarded, locations
    from loopinv.scheduling import Interleaver
    from loopinv.strengthen import StrengtheningSearch

    stats = {}
    if mode == "long":
        verify.proof_limit = lambda ms: min(8000, ms)
    timers = ((StrengtheningSearch, "__init__", "setup"), (StrengtheningSearch, "refine", "refine"),
              (syn, "obligations", "vc"), (syn, "verify", "vc"), (Interleaver, "before_pool", "early"),
              (Interleaver, "after_refine", "probe"), (syn, "fixed_predicates", "fixed"))
    timers += ((guarded.GuardedSearch, "select", "mask"),)
    for owner, name, key in timers:
        timed(owner, name, key, stats)
    synthesize, fallback = verify.synthesize, verify.accelerated_bmc

    # Observe the last full language tried, before the ordinary ICE rebuild.
    bank = None
    latest = {}
    original = guarded.GuardedSearch.select

    def selection(self, history, budget):
        nonlocal bank
        bank = self
        result = original(self, history, budget)
        if result is None:
            latest.update(fallback="repair" if latest.get("viable") else "inconsistent")
        return result

    guarded.GuardedSearch.select = selection

    def watch(owner, record):
        viable = owner.viable_mask

        def observe_mask(*args, **kwargs):
            live = viable(*args, **kwargs)
            record["viable"] = live is not None
            return live
        owner.viable_mask = observe_mask

    local = {}
    watch(guarded, latest)
    watch(locations, local)
    search = locations.attempt

    def location(*args, **kw):
        result, metrics = search(*args, **kw)
        if metrics:
            emit(location=dict(metrics, **local))
        return result, metrics

    locations.attempt = location

    def observe(*args, **kw):
        nonlocal bank
        bank = None
        latest.clear()
        stats.clear()
        stats.update({k + "_ms": 0.0 for _, _, k in timers}, ready=0, pool=0, stop="")
        result = synthesize(*args, **kw)
        stats.update(cap_ms=kw["timeout_ms"], layered=kw["layered"], status=result.status,
                     elapsed_ms=result.elapsed_ms, select_ms=result.selection_ms, rounds=result.rounds,
                     samples=len(result.history), queries=sum(result.queries.values()), reason=result.reason)
        if bank is not None:
            stats.update(**bank.stats, **latest, axes=len(bank.axes), bits=len(bank.bits),
                         constants=len(bank.constants), guards=len(bank.guards),
                         unary=sum(len(axis)==1 for axis in bank.axes),
                         pos=len(bank.positives), neg=len(bank.negatives), edges=len(bank.edges))
            # Only save examples for the finite-language check, never feed these
            # or any external information back to the solver.
            if mode == "profile":
                emit(bank=dict(axes=bank.axes, constants=bank.constants, bits=bank.bits,
                               guards=bank.guards,
                               examples=[(ex.phase, ex.state, ex.next_state) for ex in bank.history]))
        emit(attempt={k: round(v, 3) if isinstance(v, float) else v for k, v in stats.items()})
        return result

    def completion(*args, **kw):
        emit(fallback_start=monotonic())
        return fallback(*args, **kw)

    verify.synthesize, verify.accelerated_bmc = observe, completion
    answer = verify.solve(program.loop, METHOD, timeout_ms=wall.remaining_ms())
    if answer["status"] == "VIOLATED":
        emit(status="CONFLICT")
        return
    if answer["status"] == "PROVED":
        program.check_invariant(answer["invariant"], wall)
        wall.remaining_ms()
        emit(status="PROVED", certificate=answer["invariant"])
    else:
        emit(status="UNKNOWN")


def worker(mode, package, path, limit):
    sys.path[:0] = [str(package.parent), str(Path(__file__).resolve().parent)]
    from loopinv import chc, ice, verify
    if Path(verify.__file__).parent != package:
        raise RuntimeError("wrong solver package")
    wall = ice.Budget(limit)
    try:
        program = chc.load_chc(path, budget=wall)
        emit(import_ms=round((monotonic() - wall.started)*1000, 3))
        profile(program, mode, wall)
    except ice.SearchStopped as exc:
        emit(status="UNKNOWN", reason=str(exc))
    except MemoryError:
        emit(status="OOM")


def run_one(job, *, package, limit_ms, memory):
    h, raw, mode = job
    with tempfile.TemporaryDirectory(prefix="chc-residual-") as tmp:
        path = Path(tmp) / "input.smt2"
        path.write_bytes(raw)
        cmd = ["prlimit", "--core=0", f"--as={memory}", "--", sys.executable, "-I", "-B",
               Path(__file__).resolve(), "--worker", mode, package, path, str(limit_ms)]
        start = monotonic()
        try:
            r = subprocess.run(cmd, capture_output=True, cwd=tmp, timeout=limit_ms / 1000)
            elapsed = (monotonic() - start)*1000
            output, code = r.stdout, r.returncode
            error = " ".join(r.stderr.decode(errors="replace").split())[-240:]
        except subprocess.TimeoutExpired as exc:
            elapsed, output, code = limit_ms, exc.stdout or b"", None
    row = dict(sha256=h, mode=mode, elapsed_ms=round(min(limit_ms, elapsed), 3), attempts=[])
    for line in output.splitlines():
        if line.startswith(b"{") and line.endswith(b"}"):
            event = json.loads(line)
            if "attempt" in event:
                row["attempts"].append(event.pop("attempt"))
            row.update(event)
    if "fallback_start" in row:
        offset = (row.pop("fallback_start") - start) * 1000
        row["fallback_ms"] = round(max(0, row["elapsed_ms"] - offset), 3)
    if row.get("status") == "CONFLICT":
        raise ValueError(f"unexpected refutation {h}")
    if code is None or elapsed > limit_ms:
        row.update(status="TIMEOUT")
        row.pop("certificate", None)
    elif code:
        if "memory" in error.lower() or "bad_alloc" in error:
            row.update(status="OOM")
        else:
            row.update(status="ERROR", reason=f"exit {code} {error}".replace(str(ROOT), "<project>"))
    if "status" not in row:
        raise ValueError(f"no result {h}")
    return row


def config(mode, workers):
    import z3
    from . import chc_baseline as base, chc_locations as loc, chc_report as old, chc_gap, chc26
    return dict(mode=mode, workers=workers, solver_sha256=SOURCE, commit=COMMIT,
                runner_sha256=base.sha(Path(__file__)), helper_sha256=base.sha(Path(chc_gap.__file__)),
                main_sha256=base.sha(loc.ARCHIVE/(METHOD+".csv")),
                baseline_sha256=base.sha(old.ARCHIVE/"results.csv"), dev_sha256=chc26.PARTITIONS["dev"],
                memory=base.LIMIT_AS, timeout_ms=base.LIMIT_MS, z3=z3.get_version_string())


def run(folder, workers, modes):
    from . import pinned, chc_native_gap
    gap, *_ = cohort()
    inputs = chc_native_gap.inputs_for(gap)
    if workers < 1 or workers > len(os.sched_getaffinity(0)):
        raise ValueError("invalid worker count")
    folder.mkdir(exist_ok=True, parents=True)
    with pinned.package(commit=COMMIT, source_sha256=SOURCE) as pkg:
        for mode in modes:
            cfg = config(mode, workers)
            job = partial(run_one, package=pkg, limit_ms=cfg["timeout_ms"], memory=cfg["memory"])
            with (folder / (mode+".jsonl")).open("x") as f, ThreadPoolExecutor(workers) as pool:
                print(json.dumps(cfg), file=f, flush=True)
                counts = Counter()
                tasks = [(h, inputs[h], mode) for h in sorted(gap)]
                for row in pool.map(job, tasks):
                    print(json.dumps(row, separators=(",", ":")), file=f, flush=True)
                    counts[row["status"]] += 1
                print(mode, dict(counts), flush=True)


if __name__ == "__main__":
    if sys.argv[1:2] == ["--worker"]:
        worker(sys.argv[2], Path(sys.argv[3]), Path(sys.argv[4]), int(sys.argv[5]))
    else:
        parser = argparse.ArgumentParser(description=__doc__)
        parser.add_argument("--output", type=Path, default=OUT)
        parser.add_argument("--workers", type=int, default=14)
        parser.add_argument("--modes", nargs="+", choices=MODES, default=MODES)
        args = parser.parse_args()
        run(args.output, args.workers, args.modes)
