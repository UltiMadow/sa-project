"""Inspect the residual Spacer/Golem gap of frozen reserved-or on the development split."""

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
OUT = ROOT / "build/chc26/reserve-gap"
ARCHIVE = ROOT / "benchmarks/chc26/reserve-gap"
COMMIT = "c517570c7022a94e9fe2ff257cd3b94d94ee6d1f"
SOURCE = "f38831790c4ad4c22ea58982316d422a21e8ca61149d15e1bb15ceeecf7a6370"
METHOD = "reserved-or"
MODES = ("profile", "time", "rounds", "both")


def cohort():
    from . import chc_reserve_report as ref
    parent = ref.run.ARCHIVE
    if ref.manifest(parent) != (parent/"SHA256SUMS").read_text():
        raise ValueError("primary archive changed")
    settings, info, data, *_ = ref.load(parent)
    if settings[METHOD]["solver_sha256"] != SOURCE:
        raise ValueError("wrong reserve snapshot")
    _, _, table = ref.old.load(ref.old.ARCHIVE)
    gap = ref.native.select_gap(data[METHOD],table)
    if (len(info) != 805 or Counter(info[h]["shape"] for h in gap) !=
            dict(mixed=28, multi=23, integer=9)):
        raise ValueError("development cohort changed")
    return gap, info, data, table


def emit(**values):
    print(json.dumps(values, separators=(",", ":")), flush=True)


def configure(mode, locations, pairs, contexts):
    # Reuse the earlier controlled changes to location and pair search.
    import chc_stable_gap as previous
    previous.configure(mode,locations,pairs)
    if mode in ("rounds","both"):
        contexts.ROUNDS *= 3
    if mode in ("time","both"):
        import inspect
        src = inspect.getsource(contexts.attempt)
        for a,b in (("Budget(1350)","Budget(2700)"),("start+.36*","start+.60*")):
            if src.count(a)!=1:
                raise ValueError("context budget control changed")
            src = src.replace(a,b)
        exec(compile(src,contexts.__file__,"exec"),vars(contexts))


def profile(program, mode, wall):
    from loopinv import contexts, disjunctions as pairs, locations, verify, ranked, local_or
    configure(mode, locations, pairs, contexts)
    synth, finish = verify.synthesize, verify.accelerated_bmc
    loc, pair = locations.attempt, pairs.attempt
    refine, cert = locations.LocationMasks.refine, locations.Graph.certificate
    learn, close, choose = pairs.learn, pairs.Separators.close, pairs.Separators.select
    local, last, banks, observations = {}, {}, {}, []
    timers = Counter()
    loop = program.loop
    emit(shape=dict(bits=len(loop.bool_slots), slots=len(loop.state), relations=len(loop.relation_arities),
                    edges=len(loop.relation_edges)))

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


    def observe(self, before, after):
        if mode == "profile":
            observations.append((before, after))
            banks["location"] = self
        return refine(self,before,after)

    def certificate(self,*args,**kw):
        try:
            text = cert(self,*args,**kw)
            local["printed"] = True
            return text
        except Exception as exc:
            local.setdefault("certificate_errors",[]).append(str(exc)[:100])
            raise

    def location(*args,**kw):
        proof, metrics = loc(*args,**kw)
        if metrics:
            emit(location=dict(metrics,**local))
        return proof, metrics

    def capture(loop,bank,history,*args,**kw):
        banks["pair"] = bank,history
        last["start_rounds"] = args[2]["rounds"]
        return learn(loop,bank,history,*args,**kw)

    def state(self):
        return local if isinstance(self,local_or.LocalSeparators) else last

    def closure(self):
        ok = close(self)
        state(self)["viable"] = ok
        return ok

    def extract(self,**kw):
        stats = state(self)
        stats.update(arithmetic=self.arithmetic,rejected=None,viable=None)
        result = choose(self,**kw)
        stats["rejected"] = result is None
        return result

    def pair_stage(*args,**kw):
        proof, metrics, fresh = pair(*args,**kw)
        if metrics:
            emit(pair=dict(metrics,**last,added=len(fresh)))
        return proof, metrics, fresh

    def dump():
        emit(timings={k:round(1000*v,3) for k,v in timers.items()})
        if mode != "profile":
            return
        if "pair" in banks and last.get("rejected"):
            b,history = banks["pair"]
            emit(pair_bank=dict(axes=b.axes,constants=b.constants,bits=b.bits,guards=b.guards,
                                examples=[(x.phase,x.state,x.next_state) for x in history]))
        if "location" in banks and local.get("rejected"):
            blocks = {i:dict(axes=b.axes,constants=b.constants,width=b.width,
                             equalities=[c.coefficients for c in extra[1:]],bounds=[c.bound for c in extra[1:]])
                      for i,(_,_,extra,b) in banks["location"].blocks.items()}
            emit(local_bank=dict(blocks=blocks,observations=observations))

    def fallback(*args,**kw):
        dump()
        emit(fallback_start=monotonic())
        return finish(*args,**kw)

    verify.synthesize,verify.accelerated_bmc = ice,fallback
    locations.attempt,pairs.attempt = location,pair_stage
    locations.Graph.certificate = measured(certificate,"cert")
    locations.Graph.compress = measured(locations.Graph.compress,"compress")
    locations.Graph.backward = measured(locations.Graph.backward,"backward")
    locations.LocationMasks.select = measured(locations.LocationMasks.select,"local_select")
    locations.LocationMasks.refine = observe
    pairs.learn = capture
    pairs.Separators.close,pairs.Separators.select = closure,measured(extract,"separate")
    pairs.GuardedSearch.select = measured(pairs.GuardedSearch.select,"guard")
    local_or.select_local = measured(local_or.select_local,"local_or")
    answer = verify.solve(program.loop, METHOD, timeout_ms=wall.remaining_ms())
    if answer["status"] == "PROVED":
        dump()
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
    with tempfile.TemporaryDirectory(prefix="chc-reserve-gap-") as tmp:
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
    from . import chc_baseline as base, chc_reserve as ref, chc_report as old, chc26, chc_stable_gap
    return dict(mode=mode, workers=workers, solver_sha256=SOURCE, commit=COMMIT,
                runner_sha256=base.sha(Path(__file__)),controls_sha256=base.sha(Path(chc_stable_gap.__file__)),
                main_sha256=base.sha(ref.ARCHIVE/"runs.csv"),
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
        parser.add_argument("--workers", type=int, default=12)
        parser.add_argument("--modes", nargs="+", choices=MODES, default=MODES)
        args = parser.parse_args()
        run(args.output, args.workers, args.modes)
