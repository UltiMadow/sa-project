"""One-factor diagnostic routes, installed only in isolated development workers."""

from __future__ import annotations

import argparse
import json
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from functools import partial
from pathlib import Path

MODES = ("direct", "octagon", "mask_first", "uncompressed")


def target(mode, row):
    shape = row["shape"]
    if mode == "direct":
        return shape["relations"] == 1
    if mode == "octagon":
        return "contexts" in row.get("pair",{})
    if mode in ("uncompressed","mask_first"):
        return shape["relations"] > 1
    raise ValueError("unknown route")


def install(mode, stats):
    from loopinv import contexts, locations
    if mode == "direct":
        from chc_stable_routes import install_direct
        install_direct(stats)
    elif mode == "octagon":
        # Extend precisely the same numeric slots and cuts by the other two
        # octagonal directions. Formulas and concrete admissions stay aligned.
        original = contexts.Regions

        class Octagon(original):
            def __init__(self, *args):
                stats["calls"] += 1
                super().__init__(*args)
                self.sums = [(i,j) for i,j in self.axes if j is not None]
                for frame, expressions in zip(self.frames,self.exprs,strict=True):
                    for i,j in self.sums:
                        term = frame[i]+frame[j]
                        expressions.extend([term,-term])

            def vector(self, point):
                from bisect import bisect_left
                return super().vector(point) + tuple(
                    bisect_left(self.cuts, s*(point[i]+point[j])) for i,j in self.sums for s in (1,-1))

        contexts.Regions = Octagon
    elif mode in ("uncompressed","mask_first"):
        def skip(*args):
            stats["calls"] += 1

        if mode == "uncompressed":
            locations.Graph.compress = skip
        else:
            locations.Graph.backward = skip
    else:
        raise ValueError("unknown route")


def worker(mode, package, path, limit):
    sys.path[:0] = [str(package.parent), str(Path(__file__).resolve().parent)]
    import chc_layers, chc_reserve_gap as run
    stats = dict(calls=0)
    install(mode,stats)
    print(json.dumps(dict(chc_layers.worker(run.METHOD,package,path,limit),**stats)))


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
    from . import chc_reserve_gap as run, pinned, chc_native_gap as native, chc_baseline as base
    gap, *_ = run.cohort()
    profile = list(map(json.loads, (folder/"profile.jsonl").read_text().splitlines()))
    if (profile[0] != run.config("profile", workers)
            or [r["sha256"] for r in profile[1:]] != sorted(gap)):
        raise ValueError("wrong default trial")
    inputs = native.inputs_for(gap)
    with pinned.package(commit=run.COMMIT, source_sha256=run.SOURCE) as pkg:
        for mode in MODES:
            cfg = dict(run.config(mode, workers), routes_sha256=base.sha(Path(__file__)),
                       direct_sha256=base.sha(Path(__file__).with_name("chc_stable_routes.py")))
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
        from . import chc_reserve_gap
        parser = argparse.ArgumentParser(description=__doc__)
        parser.add_argument("--output", type=Path, default=chc_reserve_gap.OUT)
        parser.add_argument("--workers", type=int, default=12)
        args = parser.parse_args()
        run_routes(args.output, args.workers)
