"""Targeted route controls on the development gap, never installed in LoopInv."""

from __future__ import annotations

import argparse
import json
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from functools import partial
from pathlib import Path
from types import SimpleNamespace

MODES = ("local_or", "direct")


def target(mode, row):
    from .chc_stable_samples import cause
    if mode == "local_or":
        return "pair" not in row and cause(row) == "conflict"
    if mode == "direct":
        q = row.get("pair", {})
        return "focus" in q and not q["expanded_rounds"] and cause(row) == "time"
    raise ValueError(mode)


def local_partners(blocks, left):
    """Only allow two linear atoms of distinct directions at the same location."""
    for offset, size, extra, bank in blocks.values():
        if offset <= left < offset+size:
            start = offset+len(extra)
            if left < start:
                return 0
            width = len(bank.constants)
            first = start+((left-start)//width+1)*width
            return (1 << (offset+size)) - (1 << first)
    raise ValueError("unknown mask bit")


def install_local(stats):
    import z3
    from loopinv import disjunctions as d, locations

    class Local(d.Separators):
        def __init__(self, masks, budget):
            self.blocks = masks.blocks
            super().__init__(SimpleNamespace(positives=masks.pos, negatives=masks.neg,
                                             edges=masks.edges, prefix=0, block=masks.size,
                                             levels=[masks.size]), True, budget)
            self.numbers = sum(((1 << (n-len(extra)))-1) << (offset+len(extra))
                               for offset, n, extra, _ in self.blocks.values())

        def partners(self, left):
            return self.full if left == -1 else local_partners(self.blocks, left)

    original = locations.LocationMasks.select

    def select(self, budget):
        if not stats["calls"]:
            inv = original(self, budget)
            if inv is not None:
                return inv
        stats["calls"] += 1
        engine = Local(self, budget)
        choices = engine.select()
        if choices is None:
            return None
        stats["max_pairs"] = max(stats["max_pairs"], sum(i >= 0 for i, _ in choices))
        inv = {}
        for i, (offset, size, extra, bank) in self.blocks.items():
            def atom(j):
                if not offset <= j < offset+size:
                    raise ValueError("cross-location clause")
                slot = j-offset
                a = extra[slot] if slot < len(extra) else bank.decode(slot-len(extra))
                return a.encode(self.graph.x[:bank.width])
            clauses = [atom(b) if a == -1 else z3.Or(atom(a), atom(b))
                       for a, b in choices if offset <= b < offset+size]
            inv[i] = z3.And(*clauses) if clauses else z3.BoolVal(True)
        return inv

    locations.LocationMasks.select = select


def install_direct(stats):
    from loopinv import disjunctions as d
    original = d.learn

    def direct(loop, bank, *args, **kwargs):
        stats["calls"] += 1
        # Only skip continued greedy guard selection. All ordinary and guarded
        # predicates are still available as singleton columns to Separators.
        bank.select = lambda *_: None
        return original(loop, bank, *args, **kwargs)

    d.learn = direct


def worker(mode, package, path, limit):
    sys.path[:0] = [str(package.parent), str(Path(__file__).resolve().parent)]
    import chc_layers, chc_stable_gap as run
    stats = dict(calls=0, max_pairs=0)
    (install_local if mode == "local_or" else install_direct)(stats)
    print(json.dumps(dict(chc_layers.worker(run.METHOD, package, path, limit), **stats)))


def probe(item, *, package, mode):
    from . import chc_baseline as base
    h, raw = item
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp)/"input.smt2"
        path.write_bytes(raw)
        cmd = ["prlimit", "--core=0", f"--as={base.LIMIT_AS}", "--", sys.executable, "-I", "-B",
               Path(__file__).resolve(), "--worker", mode, package, path, str(base.LIMIT_MS)]
        row = base.measure(cmd, "quadratic", path.parent)
    row.pop("method")
    return dict(sha256=h, mode=mode, **row)


def run_routes(folder, workers):
    from . import chc_stable_gap as run, pinned, chc_native_gap as native, chc_baseline as base
    gap, *_ = run.cohort()
    profile = list(map(json.loads, (folder/"profile.jsonl").read_text().splitlines()))
    if (profile[0] != run.config("profile", workers)
            or [r["sha256"] for r in profile[1:]] != sorted(gap)):
        raise ValueError("wrong default trial")
    inputs = native.inputs_for(gap)
    with pinned.package(commit=run.COMMIT, source_sha256=run.SOURCE) as pkg:
        for mode in MODES:
            cfg = dict(run.config(mode, workers), routes_sha256=base.sha(Path(__file__)))
            data = {r["sha256"]: inputs[r["sha256"]] for r in profile[1:] if target(mode, r)}
            with (folder/(mode+".jsonl")).open("x") as f, ThreadPoolExecutor(workers) as pool:
                print(json.dumps(cfg), file=f)
                job = partial(probe, package=pkg, mode=mode)
                for row in pool.map(job, sorted(data.items())):
                    print(json.dumps(row, separators=(",", ":")), file=f, flush=True)
                print("Finished", mode, len(data), flush=True)


if __name__ == "__main__":
    if sys.argv[1:2] == ["--worker"]:
        worker(sys.argv[2], Path(sys.argv[3]), Path(sys.argv[4]), int(sys.argv[5]))
    else:
        from . import chc_stable_gap
        parser = argparse.ArgumentParser(description=__doc__)
        parser.add_argument("--output", type=Path, default=chc_stable_gap.OUT)
        parser.add_argument("--workers", type=int, default=14)
        args = parser.parse_args()
        run_routes(args.output, args.workers)
