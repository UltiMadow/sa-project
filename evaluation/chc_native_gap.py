"""Probe proof search on the dev-only union of the Spacer and Golem gaps."""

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
OUT = ROOT / "build/chc26/native-gap"
ARCHIVE = ROOT / "benchmarks/chc26/native-gap"
COMMIT = "2aaa7e5827814a0c9d839f2a10007e4ad505af35"
SOURCE = "8b9d86cf084912a52b1f0203cbb2d40730386eebf45d0e9f8e37dc2c0c820e4e"
PROFILES = ("probe-first", "long-proof")
MODES = PROFILES + ("bounds", "relations")


def select_gap(main, table):
    if main.keys() != table.keys():
        raise ValueError("unpaired inputs")
    gap = {}
    for h, r in main.items():
        owners = [m for m in ("spacer", "golem") if table[h][m]["status"] == "PROVED"]
        if owners and r["status"] != "PROVED":
            if r["status"] == "VIOLATED":
                raise ValueError("conflicting decisions")
            gap[h] = "+".join(owners)
    return gap


def cohort():
    from . import chc_portfolio_report as port, chc_report as old
    settings, meta, _, _, data = port.load(port.run.ARCHIVE)
    if settings[port.E]["solver_sha256"] != SOURCE:
        raise ValueError("unexpected main version")
    _, _, table = old.load(old.ARCHIVE)
    main = data[port.E]
    gap = select_gap(main, table)
    if len(main) != 805 or len(gap) != 190:
        raise ValueError("unexpected development cohort")
    return gap, meta, main, table


def inputs_for(gap):
    from . import chc26
    inputs = {h: raw for h, raw in chc26.load_dev() if h in gap}
    if inputs.keys() != gap.keys():
        raise ValueError("missing development input")
    return inputs


def emit(**values):
    print(json.dumps(values, separators=(",", ":")), flush=True)


def profile(program, mode, wall):
    from chc_gap import timed
    from loopinv import synthesis as syn, verify
    from loopinv.scheduling import Interleaver
    from loopinv.strengthen import StrengtheningSearch

    stats = {}
    if mode == "long-proof":
        verify.proof_limit = lambda ms: min(8000, ms)
    timers = ((StrengtheningSearch, "__init__", "setup"), (StrengtheningSearch, "refine", "refine"),
              (syn, "obligations", "vc"), (syn, "verify", "vc"), (Interleaver, "before_pool", "early"),
              (Interleaver, "after_refine", "probe"), (syn, "fixed_predicates", "fixed"))
    for owner, name, key in timers:
        timed(owner, name, key, stats)
    synthesize, fallback = verify.synthesize, verify.accelerated_bmc

    def observe(*args, **kw):
        stats.clear()
        stats.update({k + "_ms": 0.0 for _, _, k in timers}, ready=0, pool=0, stop="")
        result = synthesize(*args, **kw)
        stats.update(cap_ms=kw["timeout_ms"], layered=kw["layered"], status=result.status,
                     elapsed_ms=result.elapsed_ms, select_ms=result.selection_ms, rounds=result.rounds,
                     samples=len(result.history), queries=sum(result.queries.values()),
                     linear=bool(result.schedule and result.schedule.get("entered")), reason=result.reason)
        emit(attempt={k: round(v, 3) if isinstance(v, float) else v for k, v in stats.items()})
        return result

    def completion(*args, **kw):
        emit(fallback_start=monotonic())
        return fallback(*args, **kw)

    verify.synthesize, verify.accelerated_bmc = observe, completion
    answer = verify.solve(program.loop, "probe-first", timeout_ms=wall.remaining_ms())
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
        if mode in PROFILES:
            profile(program, mode, wall)
        else:
            from chc_native_language import diagnose
            diagnose(program, mode, wall, emit)
    except ice.SearchStopped as exc:
        emit(status="UNKNOWN", reason=str(exc))
    except MemoryError:
        emit(status="OOM")


def run_one(job, *, package, limit_ms, memory):
    h, raw, mode = job
    with tempfile.TemporaryDirectory(prefix="chc-native-") as tmp:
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
    from . import chc_baseline as base, chc_portfolio as port, chc_report as old, chc_gap, chc26
    path = Path(__file__)
    helper = Path(chc_gap.__file__) if mode in PROFILES else path.with_name("chc_native_language.py")
    return dict(mode=mode, workers=workers, solver_sha256=SOURCE, commit=COMMIT,
                runner_sha256=base.sha(path), helper_sha256=base.sha(helper),
                main_sha256=base.sha(port.ARCHIVE/"probe-first.csv"),
                baseline_sha256=base.sha(old.ARCHIVE/"results.csv"), dev_sha256=chc26.PARTITIONS["dev"],
                memory=base.LIMIT_AS, timeout_ms=base.LIMIT_MS, z3=z3.get_version_string())


def run(folder, workers, modes):
    from . import pinned
    gap, *_ = cohort()
    inputs = inputs_for(gap)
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
