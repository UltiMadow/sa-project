"""Controlled context-domain probes for the frozen mixed development subset.

No phase here runs in the timed solver. A collision is a finite set of mandatory
Horn implications, not an executable error trace. Save the log for independent
fixed-domain, exact-difference and convex-hull replay.
"""
import argparse
import json
import os
from pathlib import Path
import sys
import tempfile
from time import monotonic

HERE = Path(__file__).resolve()
STAGES = ("fixed", "all_bits", "thresholds", "split")
SLICE = 6000


def project(h, batch):
    for mode in ("default", "extra"):
        row, = [r for r in batch if r["mode"] == mode and r["sha256"] == h]
        for e in row["events"]:
            if e["event"] == "context" and e["stats"].get("bits"):
                return tuple(e["stats"]["bits"]), mode
    raise ValueError("missing original Boolean projection "+h)


def enrich(bank, constants):
    extra = set(range(-8, 9))
    for c in sorted(set(constants), key=lambda k: (abs(k), k))[:32]:
        extra.update(x+d for x in (c, -c) for d in (-1, 0, 1))
    bank.cuts = sorted(set(bank.cuts) | extra)
    bank.atoms = [({}, [[None]*len(bank.cuts) for _ in xs]) for xs in bank.exprs]


def split_policy(history, splits, budget):
    """Separate one mixed cell using an existing atom or an omitted control."""
    from loopinv.separators import Clause, Bound
    bank = history.bank
    for link in reversed(history.path()):
        budget.remaining_ms()
        support = history.supports(link, at_use=True)
        target = link.demand
        if not support or target in support:
            continue
        base = link.version.key[:len(bank.bits)]
        for bit in sorted(set(history.loop.bool_slots)-set(bank.bits)):
            if any(p[bit] != target[bit] for p in support):
                splits.setdefault(base, []).append(Clause((Bound(bit, None, 0),), "bit"))
                return True
        # Pick a direction where a support satisfies the immediately tighter
        # threshold, so the target is not in the support's half.
        goal = bank.vector(target)
        vectors = [bank.vector(p) for p in support]
        scored = [(sum(v[k] < t for v in vectors), k) for k, t in enumerate(goal) if t]
        hits, k = max(scored, default=(0, 0))
        if hits:
            i, j = bank.axes[k//2]
            if k%2:
                i, j = j, i
            atom = Bound(i, j, bank.cuts[goal[k]-1])
            splits.setdefault(base, []).append(Clause((atom,), "existing"))
            return True
    return False


def probe(p, chosen, mode):
    import z3
    from loopinv import contexts, ice, zone_refinement as zone
    from loopinv.provenance import Recorder, History
    from loopinv.ice import Counterexample

    loop = p.loop
    start = monotonic()
    budget = ice.Budget(SLICE)
    bits = tuple(loop.bool_slots) if mode == "all_bits" else tuple(chosen)
    stats, splits, seeds = {}, {}, []
    result = dict(mode=mode, bits=bits, runs=0, rounds=0, regions=0)
    try:
        for _ in range(20 if mode == "split" else 1):
            bank = zone.Partitioned(loop, bits, splits)
            if mode == "thresholds":
                enrich(bank, loop.constants)
            rec = Recorder()
            stats = {}
            result["runs"] += 1
            try:
                proof = contexts.refine(loop, seeds, budget, stats, cache_certificate=True,
                                        cache_atoms=True, provenance=rec, regions=bank)
            finally:
                result["rounds"] += stats.get("rounds", 0)
                result["regions"] = max(result["regions"], len(bank.levels))
            if proof:
                p.check_invariant(proof[1], ice.Budget(5000))
                result.update(stop="proved", proof=proof[1])
                break
            if not rec.log["collision"]:
                result.update(stop=stats["stop"])
                break
            result.update(stop="collision")
            if mode != "split":
                result["log"] = rec.log
                break
            history = History(loop, rec.log, bank=zone.Partitioned(loop, bits, splits))
            if not split_policy(history, splits, budget):
                result.update(stop="no separating atom")
                break
            seeds = [Counterexample("initialization", e.point) if e.source is None
                     else Counterexample("preservation", e.source, e.point) for e in history.events]
            seeds.append(Counterexample("exit", history.bad))
        else:
            result.update(stop="split limit")
    except (ice.SearchStopped, RecursionError, z3.Z3Exception) as exc:
        result.update(stop=str(exc)[:100])
    result.update(ms=round((monotonic()-start)*1000, 2), cuts=sum(map(len, splits.values())))
    return result


def child(pkg, path, bits):
    sys.path.insert(0, str(pkg.parent))
    from loopinv import chc, contexts
    if Path(chc.__file__).parent != pkg:
        raise ValueError("expected frozen package")
    p = chc.load_chc(path, timeout_ms=20000)
    if not set(bits) <= set(p.loop.bool_slots) or len(set(bits)) != min(len(p.loop.bool_slots), 8):
        raise ValueError("bad projection")
    contexts.MAX_REGIONS, contexts.ROUNDS = 256, 2048
    for mode in STAGES:
        if mode == "all_bits" and len(bits) == len(p.loop.bool_slots):
            continue
        row = probe(p, bits, mode)
        print(json.dumps(row, separators=(",", ":")), flush=True)
        if mode == "fixed" and row["stop"] == "proved":
            break


def job(h, raw, bits, source, pkg):
    from .chc_next import stage
    cpu, = os.sched_getaffinity(0)
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp)/"input.smt2"
        path.write_bytes(raw)
        cmd = ["prlimit", "--core=0", f"--as={stage.base.LIMIT_AS}", "--", sys.executable,
               "-I", "-B", HERE, "--worker", pkg, path, json.dumps(bits)]
        costs, out, err, code = stage.run.timed(cmd, tmp, 60000)
        if code != 0:
            raise ValueError((h, code, err.decode(errors="replace")[-1200:]))
        records = [json.loads(x) for x in out.splitlines()]
        return dict(sha256=h, cpu=cpu, source=source, stages=records, **costs)


def run(folder, workers):
    from . import hull_release as release
    from .mixed_budget import cohort
    stage = release.stage
    info, _ = cohort()
    cpus = sorted(os.sched_getaffinity(0))[:workers]
    if not 0 < workers == len(cpus):
        raise ValueError("invalid workers")
    dev = dict(stage.chc26.load_dev())
    budget = folder/"budget.jsonl"
    batches = {b[0]["sha256"]: b for b in map(json.loads, budget.read_text().splitlines())}
    if sorted(batches) != list(info):
        raise ValueError("expected all 71 budget probes")
    cfg = dict(commit=release.RELEASE, folder_sha=stage.base.sha(budget), script=stage.base.sha(HERE),
               source=release.SOURCE_SHA, cpus=cpus, limit_ms=SLICE, regions=256, rounds=2048)
    meta, raw = folder/"domain.json", folder/"domain.jsonl"
    if meta.exists():
        if cfg != json.loads(meta.read_text()):
            raise ValueError("different setup")
    elif raw.exists():
        raise ValueError("unidentified data")
    else:
        meta.write_text(json.dumps(cfg, indent=2)+"\n")
    done = {json.loads(line)["sha256"] for line in raw.read_text().splitlines()} if raw.exists() else set()
    tasks = [(h, dev[h], *project(h, batches[h])) for h in info if h not in done]
    with (stage.pinned.package(commit=release.RELEASE, source_sha256=release.SOURCE_SHA) as pkg,
          raw.open("a") as out):
        for r in stage.run.blocks(tasks, [[c] for c in cpus], job, pkg):
            out.write(json.dumps(r, separators=(",", ":"))+"\n")
            out.flush()
            print(r["sha256"][:8], *[s["stop"] for s in r["stages"]], flush=True)


if __name__ == "__main__":
    if sys.argv[1:2] == ["--worker"]:
        child(Path(sys.argv[2]), Path(sys.argv[3]), json.loads(sys.argv[4]))
    else:
        parser = argparse.ArgumentParser(description=__doc__)
        parser.add_argument("folder", type=Path)
        parser.add_argument("--workers", type=int, default=12)
        args = parser.parse_args()
        run(args.folder, args.workers)
