"""Trace the frozen early-hull proof stages on the 71 development misses only."""
import argparse
import json
import os
from pathlib import Path
import sys
import tempfile
from time import monotonic

HERE = Path(__file__).resolve()
ARMS = {"default": 10000, "extra": 30000}


def cohort():
    from . import hull_release as release
    from .chc_deep_gap_report import ENGINES
    info, *_ = release.cohort()
    root = release.ROOT/"hull-release"
    cfg, data = release.report.read(root, info)
    release.validate(cfg, release.protocol("dev", release.METHODS, sorted(info)))
    rows = data[release.EARLY]
    ids = {h for h, r in info.items() if r["shape"] == "mixed"
           and r["label"] in ("sat", "sat_validated") and rows[h]["status"] != "PROVED"}
    ext = {h: [m for m in ENGINES if info[h][m] == "PROVED"] for h in ids}
    if (len(ids) != 71 or sum(bool(v) for v in ext.values()) != 30 or
            any(rows[h]["status"] != "TIMEOUT" for h in ids)):
        raise ValueError("not the frozen mixed cohort")
    return {h: info[h] for h in sorted(ids)}, ext


def emit(event, **kw):
    print(json.dumps(dict(event=event, **kw), separators=(",", ":")), flush=True)


class Exhausted(Exception):
    pass


def worker(pkg, path, mode):
    sys.path.insert(0, str(pkg.parent))
    from loopinv import ice, chc, verify, disjunctions, contexts, zone_refinement as zone
    if Path(verify.__file__).parent != pkg:
        raise ValueError("not the frozen solver")
    wall = ice.Budget(ARMS[mode])
    p = chc.load_chc(path, budget=wall)
    emit("load", bits=len(p.loop.bool_slots), width=len(p.loop.state))
    orig_ctx, orig_try = contexts.refine, disjunctions.attempt
    orig_pairs, orig_zone = disjunctions.learn, zone.refine_again

    def elapsed():
        return round(1000*(monotonic()-wall.started), 2)

    def trace_ctx(loop, history, budget, stats, *args, **kw):
        if kw.get("regions") is not None:
            return orig_ctx(loop, history, budget, stats, *args, **kw)
        # Only a lazy retry of a lost collision gets a larger window.
        if mode == "extra" and kw.get("provenance") and not args:
            budget.deadline = min(wall.deadline-1, monotonic()+3)
        start = elapsed()
        try:
            return orig_ctx(loop, history, budget, stats, *args, **kw)
        except ice.SearchStopped as e:
            stats["stop"] = str(e)
            raise
        finally:
            emit("context", start=start, end=elapsed(), stats=stats)

    def extend_pairs(*args, **kw):
        budget = args[4]
        if mode == "extra":
            budget.deadline = min(wall.deadline-1, budget.deadline+6)
        emit("guard", start=elapsed(), left=round((budget.deadline-monotonic())*1000))
        return orig_pairs(*args, **kw)

    def extend_zone(loop, log, budget, stats, strategy):
        if mode == "extra":
            budget.deadline = min(wall.deadline-1, monotonic()+10)
        emit("zone", start=elapsed(), left=round((budget.deadline-monotonic())*1000))
        return orig_zone(loop, log, budget, stats, strategy)

    def trace_pair(loop, first, arithmetic, outer, **kw):
        # Use the ordinary schedule through ICE. The parent deadline controls
        # admission of the lazy restart after the guarded learner.
        if mode == "extra":
            outer.deadline = wall.deadline
        emit("pairs", start=elapsed(), ice_rounds=first.rounds)
        result = orig_try(loop, first, arithmetic, outer, **kw)
        emit("out", end=elapsed(), stats=result[1])
        return result

    def finish(*args, **kw):
        raise Exhausted

    contexts.refine, disjunctions.attempt = trace_ctx, trace_pair
    disjunctions.learn, zone.refine_again = extend_pairs, extend_zone
    verify.accelerated_bmc = finish
    try:
        result = verify.solve(p.loop, "early-hull", timeout_ms=10000-round(elapsed()))
        if result["status"] == "VIOLATED":
            raise ValueError("contradictory decision")
        if result["status"] == "PROVED":
            p.check_invariant(result["invariant"], wall)
            emit("end", status="PROVED", proof=result["invariant"], reason=result["reason"], ms=elapsed())
        else:
            emit("end", status=result["status"])
    except Exhausted:
        emit("end", status="EXHAUSTED")
    except ice.SearchStopped as exc:
        emit("end", status="UNKNOWN", reason=str(exc))


def job(h, raw, modes, pkg):
    from .chc_next import stage
    cpu, = os.sched_getaffinity(0)
    batch = []
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp)/"input.smt2"
        path.write_bytes(raw)
        for mode in modes:
            cmd = ["prlimit", "--core=0", f"--as={stage.base.LIMIT_AS}", "--", sys.executable,
                   "-I", "-B", HERE, "--worker", pkg, path, mode]
            costs, out, err, code = stage.run.timed(cmd, tmp, ARMS[mode])
            if code:
                raise ValueError((h, mode, err.decode(errors="replace")[-1000:]))
            events = [json.loads(x) for x in out.split(b"\n")[:-1] if x]
            status = events[-1]["status"] if code == 0 else "TIMEOUT"
            batch.append(dict(sha256=h, cpu=cpu, mode=mode, status=status, events=events, **costs))
    return batch


def run(root, workers):
    from . import hull_release as release
    stage = release.stage
    info, _ = cohort()
    cpus = sorted(os.sched_getaffinity(0))[:workers]
    if not 0 < workers == len(cpus):
        raise ValueError("invalid CPU assignment")
    dev = dict(stage.chc26.load_dev())
    cfg = dict(commit=release.RELEASE, package=release.SOURCE_SHA, ids=list(info),
               runner=stage.base.sha(HERE), cpus=cpus, limits=ARMS,
               timer=stage.base.sha(Path(stage.run.__file__)), memory=stage.base.LIMIT_AS)
    root.mkdir(exist_ok=True, parents=True)
    config, records = root/"budget.json", root/"budget.jsonl"
    if config.exists():
        if json.loads(config.read_text()) != cfg:
            raise ValueError("different setup")
    elif records.exists():
        raise ValueError("unexpected records")
    else:
        config.write_text(json.dumps(cfg, indent=2)+"\n")
    done = {json.loads(line)[0]["sha256"] for line in records.read_text().splitlines()} if records.exists() else set()
    tasks = [(h, dev[h], list(ARMS)[::-1] if i%2 else list(ARMS))
             for i, h in enumerate(info) if h not in done]
    with (stage.pinned.package(commit=release.RELEASE, source_sha256=release.SOURCE_SHA) as pkg,
          records.open("a") as out):
        for batch in stage.run.blocks(tasks, [[c] for c in cpus], job, pkg):
            out.write(json.dumps(batch, separators=(",", ":"))+"\n")
            out.flush()
            print(batch[0]["sha256"][:8], *[r["status"] for r in batch], flush=True)


if __name__ == "__main__":
    if sys.argv[1:2] == ["--worker"]:
        worker(Path(sys.argv[2]), Path(sys.argv[3]), sys.argv[4])
    else:
        parser = argparse.ArgumentParser(description=__doc__)
        parser.add_argument("folder", type=Path)
        parser.add_argument("--workers", type=int, default=12)
        args = parser.parse_args()
        run(args.folder, args.workers)
