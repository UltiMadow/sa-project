"""Counterfactual controls, kept separate from the frozen-A measurements."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from time import monotonic


def continue_masks():
    """Continue exactly the same learner after the original 384th sample.

    Only applies to conjunctions. No extension of the parent deadline, change
    to the space, or relaxation of the original certificate check.
    """
    from loopinv import locations
    from chc_search_probe import emit, remaining

    learn = locations.LocationMasks.learn

    def extended(self, budget, stats, **kw):
        inv = learn(self, budget, stats, **kw)
        if (inv is not None or stats.get("local_rounds") or stats["mask_samples"] != 384):
            return inv
        emit(stage="continue", left=remaining(budget))
        progress = kw["progress"]
        for i in range(385, 513):
            if remaining(budget) < 110:
                break
            stats["mask_rounds"] = i
            inv = self.select(budget)
            if inv is None:
                break
            sample = locations.violation(self.graph, inv, budget)
            if sample is None:
                return inv
            self.refine(*sample)
            stats["mask_samples"] += 1
            if not progress.record(sample, i, 256):
                break
        return None
    locations.LocationMasks.learn = extended


def measure(item, package, cpu):
    from . import chc_search_traces as run, chc_baseline as base
    h, raw = item
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp)/"input.smt2"
        path.write_bytes(raw)
        cmd = ["prlimit", "--core=0", f"--as={base.LIMIT_AS}", "--", sys.executable,
               "-I", "-B", Path(__file__).resolve(), "--worker", package, path,
               str(base.LIMIT_MS), str(cpu)]
        start = monotonic()
        try:
            proc = subprocess.run(cmd, stdout=subprocess.PIPE, check=True, cwd=tmp,
                                  stdin=subprocess.DEVNULL, timeout=base.LIMIT_MS/1000)
            result = run.decode(proc.stdout, (monotonic()-start)*1000, False)
        except subprocess.TimeoutExpired as exc:
            result = run.decode(exc.stdout or b"", base.LIMIT_MS, True)
    return dict(sha256=h, cpu=cpu, **result)


def controls(root):
    from . import chc_search_traces as run, pinned
    cases = {h[:8]: (h, raw) for h, raw in run.cohort().items()}
    cpus = sorted(os.sched_getaffinity(0))
    if len(cpus) < 6:
        raise RuntimeError("controls require six available logical CPUs")
    with (pinned.package(commit=run.A_COMMIT, source_sha256=run.A_SOURCE) as pkg,
          ThreadPoolExecutor(6) as pool, (root/"controls.jsonl").open("x") as f):
        # Compare one NetBSD process per CPU with two sharing one CPU.
        # Assign the same number of jobs in both arms. Swap order for block 2.
        for batch, mode in enumerate(("single", "shared", "continue", "shared", "single", "continue")):
            key = "f1529bb0" if mode == "continue" else "297dc4b9"
            slots = [-1]*6 if mode == "continue" else cpus[:6] if mode == "single" else cpus[:3]*2
            for j, row in enumerate(pool.map(lambda cpu: measure(cases[key], pkg, cpu), slots)):
                print(json.dumps(dict(mode=mode, trial=6*(batch//3)+j+1, **row), separators=(",", ":")),
                      file=f, flush=True)
            print(mode, flush=True)


if __name__ == "__main__":
    if sys.argv[1:2] == ["--worker"]:
        _, _, pkg, path, ms, cpu = sys.argv
        if int(cpu) >= 0:
            os.sched_setaffinity(0, {int(cpu)})
        sys.path[:0] = [str(Path(pkg).parent), str(Path(__file__).resolve().parent)]
        import chc_search_probe
        if int(cpu) < 0:
            continue_masks()
        chc_search_probe.main(Path(pkg), Path(path), int(ms), 0)
    else:
        from . import chc_search_traces as run
        parser = argparse.ArgumentParser(description=__doc__)
        parser.add_argument("--output", type=Path, default=run.OUT)
        controls(parser.parse_args().output)
