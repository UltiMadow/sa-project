"""Revisit only the archived M10.1 development collisions in fresh processes."""

import argparse
import csv
import hashlib
import json
from multiprocessing import get_context
from pathlib import Path
from time import monotonic

from . import chc26
from .chc_strong_details import event

ROOT = Path(__file__).resolve().parents[1]
STRONG = ROOT/"benchmarks/chc26/strong"
ARCHIVE = STRONG.parent/"paths"
MODES = ("natural", "controlled")
OUT = ROOT/"build/chc26/paths"
DIGESTS = {"profile.jsonl": "83ad7bc2a2ed17325f8020d35a26cd0ca1a8705619ad37a28068b4081b9909f1",
           "failures.csv": "63aba7cabda81c5daed83044d05b3ceb3cc9001d1b87514882e42a89f6c6101a"}


def targets():
    for name, digest in DIGESTS.items():
        if hashlib.sha256((STRONG/name).read_bytes()).hexdigest() != digest:
            raise ValueError("M10.1 inputs changed")
    with (STRONG/"failures.csv").open() as f:
        selected = {r["sha256"]: r for r in csv.DictReader(f) if r["ctx_stop"] == "unsafe abstraction"}
    probes = [json.loads(line) for line in (STRONG/"profile.jsonl").read_text().splitlines()]
    hits = {p["sha256"]: event(p,"collision") for p in probes if p["mode"] == "profile"
            and event(p,"collision")}
    if (len(hits) != 43 or hits.keys() != selected.keys() or
            sum(r["collision_separation"]=="same-point" for r in selected.values()) != 24):
        raise ValueError("wrong collision cohort")
    return selected, hits


def dev():
    selected, _ = targets()
    tasks = {h: data for h,data in chc26.load_dev() if h in selected}
    if tasks.keys() != selected.keys():
        raise ValueError("incomplete development cohort")
    return tasks


def capture(task):
    from loopinv import chc, verify
    from loopinv.ice import Budget
    from loopinv.provenance import Recorder

    class Hit(Exception):
        pass

    class UntilHit(Recorder):
        def hit(self, *args):
            super().hit(*args)
            raise Hit

    h, data, plan = task
    recorder = UntilHit()
    wall = Budget(10_000)
    p = chc.parse_chc(data.decode(), budget=wall)
    from .chc_strong_trace import region_samples
    from loopinv import contexts
    region_samples(contexts, p.loop)
    if not plan:
        return until_hit(h, p, wall, recorder, Hit)

    samples = []
    synthesize = verify.synthesize

    def observe(*args, **kwargs):
        if plan and len(samples)<len(plan):
            # Only the diagnostic replay controls the number of ICE rounds.
            # A timeout can interrupt a round before its witness was added.
            rounds, count = plan[len(samples)]
            kwargs.update(max_rounds=rounds, timeout_ms=6000)
        else:
            count = None
        result = synthesize(*args, **kwargs)
        if count is not None:
            result.history = result.history[:count]
        samples.append((result.rounds,len(result.history)))
        return result

    verify.synthesize = observe
    row = until_hit(h, p, wall, recorder, Hit)
    return dict(**row, samples=samples, plan=plan)


def until_hit(h, p, wall, recorder, hit):
    from loopinv import verify
    try:
        result, _ = verify.run_guided(p.loop, verify.INCREMENTAL_QUERIES,
                                      timeout_ms=wall.remaining_ms(), provenance=recorder)
        stop = result.get("pair_stats", {}).get("contexts", {}).get("stop", result["reason"])
    except hit:
        stop = "collision"
    return dict(sha256=h, stop=stop, capture_ms=round(1000*(monotonic()-wall.started),3), log=recorder.log)


def parallel(fn, tasks, workers):
    if workers < 1:
        raise ValueError("positive worker count required")
    # One fresh Z3 context per input also isolates the order of AST creation.
    with get_context("spawn").Pool(workers, maxtasksperchild=1) as pool:
        return list(pool.imap(fn, tasks, chunksize=1))


def save(path, rows):
    path.write_text("".join(json.dumps(r,separators=(",",":"))+"\n" for r in rows))


def read(path):
    rows = [json.loads(line) for line in path.read_text().splitlines()]
    selected, _ = targets()
    if len(rows) != len(selected) or {r["sha256"] for r in rows} != selected.keys():
        raise ValueError("expected exactly one record per target")
    return {r["sha256"]:r for r in rows}


def projection(log):
    bits = log["bits"]
    bad = log["collision"][2]
    points = sorted({tuple(p) for _,_,_,p,_ in log["events"] if all(p[i]==bad[i] for i in bits)})
    return dict(event="collision", chosen=list(bits), boolean=list(log["boolean"]),
                cuts=log["cuts"], axes=list(map(list,log["axes"])), bad=list(bad), points=list(map(list,points)))


def plans():
    probes = [json.loads(line) for line in (STRONG/"profile.jsonl").read_text().splitlines()]
    return {p["sha256"]: [(e["rounds"],e["samples"]) for e in p["events"] if e["event"]=="ice"]
            for p in probes if p["mode"]=="profile" and event(p,"collision")}


def main(output, workers):
    tasks = dev()
    output.mkdir(exist_ok=True, parents=True)
    rounds = plans()
    _, hits = targets()
    for name in MODES:
        tasks_with_plan = [(h,d,rounds[h] if name=="controlled" else None) for h,d in sorted(tasks.items())]
        rows = parallel(capture, tasks_with_plan, workers)
        save(output/(name+".jsonl"), rows)
        matched = sum(r["stop"]=="collision" and projection(r["log"]) == hits[r["sha256"]] for r in rows)
        print(name, "collisions", sum(r["stop"]=="collision" for r in rows), "matched", matched)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=OUT)
    parser.add_argument("--workers", type=int, default=6)
    args = parser.parse_args()
    main(args.output, args.workers)
