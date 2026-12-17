"""Inspect the residual Spacer/Golem gap of frozen stable-or on the development split."""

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
OUT = ROOT / "build/chc26/stable-gap"
ARCHIVE = ROOT / "benchmarks/chc26/stable-gap"
COMMIT = "b3b9d36800688e150096db2a05d4a5815fbad7b2"
SOURCE = "9e68cb30da6330083ae7bcef50750dcbf998135ab442bc44769cbe9e601cc6d6"
MODES = ("profile", "time", "rounds", "both")
METHOD = "stable-or"


def cohort():
    from . import chc_stability_report as ref, chc_native_gap as native
    settings, info, data, _ = ref.load(ref.run.ARCHIVE)
    if settings[METHOD]["solver_sha256"] != SOURCE:
        raise ValueError("wrong frozen E")
    main = data[METHOD]
    _, _, table = ref.old.load(ref.old.ARCHIVE)
    gap = native.select_gap(main, table)
    if (len(main) != 805 or Counter(info[h]["shape"] for h in gap) !=
            dict(mixed=50, multi=28, integer=9)):
        raise ValueError("development gap changed")
    return gap, info, main, table


def emit(**values):
    print(json.dumps(values, separators=(",", ":")), flush=True)


def configure(mode, locations, pairs):
    """Two independent factors, applied only in the diagnostic child."""
    if mode in ("rounds", "both"):
        locations.MAX_ROUNDS *= 3
        locations.MAX_PROPAGATIONS *= 3
        pairs.MAX_EXTRA_ROUNDS *= 3
    if mode in ("time", "both"):
        # Substitute only the local deadlines of the two proof stages. No
        # changes to the external timer, first ICE, guided BMC or validators.
        import inspect
        for module, edits in (
                (locations, (("min(4.0, left/1500)", "min(7.5, .90*left/1000)"),
                             ("start+1.5", "start+2.75"))),
                (pairs, (("min(5.5, .70*left)", "min(7.5, .90*left)"),))):
            src = inspect.getsource(module.attempt)
            for a, b in edits:
                if src.count(a) != 1:
                    raise ValueError("budget control changed")
                src = src.replace(a, b)
            exec(compile(src, module.__file__, "exec"), vars(module))


def profile(program, mode, wall):
    from loopinv import disjunctions as pairs, locations, verify, ranked
    configure(mode, locations, pairs)
    synth, finish = verify.synthesize, verify.accelerated_bmc
    loc, pair = locations.attempt, pairs.attempt
    refine, viable = locations.LocationMasks.refine, locations.viable_mask
    cert, select = locations.Graph.certificate, locations.LocationMasks.select
    learn, close = pairs.learn, pairs.Separators.close
    separate, fit = pairs.Separators.select, ranked.refine
    timers = Counter()
    local, last, banks, observations = {}, {}, {}, []
    trials = []

    def ice(*args, **kw):
        r = synth(*args, **kw)
        emit(attempt=dict(reason=r.reason, rounds=r.rounds, samples=len(r.history),
                          elapsed_ms=round(r.elapsed_ms, 3), selection_ms=round(r.selection_ms, 3)))
        return r

    def measured(fn, key):
        def wrapped(*args, **kw):
            start = monotonic()
            try:
                return fn(*args, **kw)
            finally:
                timers[key] += monotonic()-start
        return wrapped

    def mask(*args, **kw):
        live = viable(*args, **kw)
        local["viable"] = live is not None
        return live

    def choose(self, budget):
        bank = select(self, budget)
        local["rejected"] = bank is None
        return bank

    def observe(self, before, after):
        if mode == "profile":
            observations.append((before, after))
            banks["location"] = self
        return refine(self, before, after)

    def certificate(self, *args, **kw):
        try:
            text = cert(self, *args, **kw)
            local["printed"] = True
            return text
        except Exception as exc:
            local.setdefault("certificate_errors", []).append(str(exc)[:100])
            raise

    def location(*args, **kw):
        proof, metrics = loc(*args, **kw)
        if metrics:
            emit(location=dict(metrics, **local))
        return proof, metrics

    def capture(loop, bank, history, *args, **kw):
        banks["pair"] = bank, history
        return learn(loop, bank, history, *args, **kw)

    def closure(self):
        ok = close(self)
        last.update(viable=ok, arithmetic=self.arithmetic)
        return ok

    def extract(self):
        result = separate(self)
        last["rejected"] = result is None
        return result

    def trial(loop, gate, slots, copies, budget, stats):
        before = stats["rounds"]
        outcome = "interrupted"
        try:
            solved = fit(loop, gate, slots, copies, budget, stats)
            outcome = "proved" if solved else ("cap" if stats["rounds"]-before == 128 else "property")
            return solved
        finally:
            trials.append([gate, stats["rounds"]-before, outcome])

    def pair_stage(*args, **kw):
        proof, metrics, fresh = pair(*args, **kw)
        if metrics:
            emit(pair=dict(metrics, **last, trials=trials, added=len(fresh)))
        return proof, metrics, fresh

    def completion(*args, **kw):
        emit(fallback_start=monotonic())
        return finish(*args, **kw)

    def dump():
        emit(timings={k: round(1000*v, 3) for k, v in timers.items()})
        if mode != "profile":
            return
        if "pair" in banks:
            b, history = banks["pair"]
            emit(pair_bank=dict(axes=b.axes, constants=b.constants, bits=b.bits, guards=b.guards,
                                examples=[(x.phase, x.state, x.next_state) for x in history]))
        if "location" in banks:
            blocks = {i: dict(axes=b.axes, constants=b.constants, width=b.width,
                              equalities=[c.coefficients for c in extra[1:]],
                              bounds=[c.bound for c in extra[1:]])
                      for i, (_, _, extra, b) in banks["location"].blocks.items()}
            emit(local_bank=dict(blocks=blocks, observations=observations))

    def fallback(*args, **kw):
        dump()
        return completion(*args, **kw)

    verify.synthesize, verify.accelerated_bmc = ice, fallback
    locations.attempt, pairs.attempt = location, pair_stage
    locations.Graph.certificate = measured(certificate, "cert")
    locations.Graph.compress = measured(locations.Graph.compress, "compress")
    locations.Graph.backward = measured(locations.Graph.backward, "backward")
    locations.LocationMasks.select = measured(choose, "local_select")
    locations.LocationMasks.refine = observe
    locations.viable_mask = mask
    pairs.learn = capture
    pairs.Separators.close, pairs.Separators.select = closure, measured(extract, "separate")
    ranked.refine = trial
    pairs.GuardedSearch.select = measured(pairs.GuardedSearch.select, "guard_select")
    answer = verify.solve(program.loop, METHOD, timeout_ms=wall.remaining_ms())
    if answer["status"] == "VIOLATED":
        emit(status="CONFLICT")
        return
    if answer["status"] == "PROVED":
        program.check_invariant(answer["invariant"], wall)
        wall.remaining_ms()
        emit(status="PROVED", stage=answer["phase"], reason=answer["reason"], certificate=answer["invariant"])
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
    with tempfile.TemporaryDirectory(prefix="chc-stable-gap-") as tmp:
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
    from . import chc_baseline as base, chc_stability as loc, chc_report as old, chc26
    return dict(mode=mode, workers=workers, solver_sha256=SOURCE, commit=COMMIT,
                runner_sha256=base.sha(Path(__file__)),
                main_sha256=base.sha(loc.ARCHIVE/(METHOD+".csv")),
                baseline_sha256=base.sha(old.ARCHIVE/"results.csv"), dev_sha256=chc26.PARTITIONS["dev"],
                memory=base.LIMIT_AS, timeout_ms=base.LIMIT_MS, z3=z3.get_version_string())


def run(folder, workers, modes):
    from . import pinned, chc_native_gap
    gap, *_ = cohort()
    inputs = chc_native_gap.inputs_for(gap)
    if not modes or not set(modes) <= set(MODES) or workers < 1 or workers > len(os.sched_getaffinity(0)):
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
