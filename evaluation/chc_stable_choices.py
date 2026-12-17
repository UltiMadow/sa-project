"""Inspect the last ICE separator and try a larger clause limit in isolated workers."""

from __future__ import annotations

import argparse
import json
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from functools import partial
from pathlib import Path

CAP = 96
MODES = ("cap", "trim")


def rejected(pair, point):
    i, j = pair
    return bool((i == -1 or (point >> i) & 1) and (point >> j) & 1)


def trim(bank, clauses, budget):
    """Delete redundant clauses in reverse order, preserving every ICE obligation."""
    points = set(bank.positives + bank.negatives)
    points.update(v for edge in bank.edges for v in edge)
    masks = {p: sum(1 << k for k, c in enumerate(clauses) if rejected(c, p)) for p in points}

    def valid(keep):
        return (all(not masks[p] & keep for p in bank.positives)
                and all(masks[p] & keep for p in bank.negatives)
                and all(masks[p] & keep or not masks[q] & keep for p, q in bank.edges))

    live = (1 << len(clauses))-1
    if not valid(live):
        raise ValueError("inconsistent separator")
    for i in reversed(range(len(clauses))):
        budget.remaining_ms()
        if valid(live ^ (1 << i)):
            live ^= 1 << i
    return [c for i, c in enumerate(clauses) if live >> i & 1]


def failed_selection(row):
    a = row.get("pair", {})
    return a.get("arithmetic") and a.get("rejected") and a.get("viable")


def sizes(bank_data, budget):
    """Restore the exact finite basis and history. Never used in timed probes."""
    from loopinv import disjunctions as d
    from loopinv.ice import Counterexample
    bank = d.GuardedSearch.__new__(d.GuardedSearch)
    bank.axes, bank.constants = bank_data["axes"], bank_data["constants"]
    bank.guards, bank.bits = bank_data["guards"], bank_data["bits"]
    bank.prefix = 2*len(bank.bits)
    bank.block = len(bank.axes)*len(bank.constants)
    bank.levels = (bank.prefix+bank.block*(1+2*len(bank.guards)),)
    bank.positives, bank.negatives, bank.edges, bank.history, bank.points = [], [], [], [], {}
    bank.observe([Counterexample(name, tuple(x), None if y is None else tuple(y))
                  for name, x, y in bank_data["examples"]], budget)
    original = d.MAX_CLAUSES
    try:
        if d.Separators(bank, True, budget).select() is not None:
            raise ValueError("failed to reproduce 24-clause limit")
        d.MAX_CLAUSES = CAP
        clauses = d.Separators(bank, True, budget).select()
        if clauses is None:
            return None, None
        return len(clauses), len(trim(bank, clauses, budget))
    finally:
        d.MAX_CLAUSES = original


def worker(mode, package, path, limit):
    sys.path[:0] = [str(package.parent), str(Path(__file__).resolve().parent)]
    from loopinv import disjunctions as d
    import chc_layers, chc_stable_gap as run
    if Path(d.__file__).parent != package or d.MAX_CLAUSES != 24:
        raise ValueError("wrong frozen package")
    d.MAX_CLAUSES = CAP
    original = d.Separators.select
    stats = dict(max_selected=0, max_kept=0)

    def select(self):
        result = original(self)
        if result is None:
            return None
        kept = trim(self.bank, result, self.budget) if mode == "trim" else result
        stats["max_selected"] = max(stats["max_selected"], len(result))
        stats["max_kept"] = max(stats["max_kept"], len(kept))
        return kept

    d.Separators.select = select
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


def run_choices(folder, workers):
    from . import chc_stable_gap as run, pinned, chc_native_gap as native, chc_baseline as base
    gap, *_ = run.cohort()
    profile = list(map(json.loads, (folder/"profile.jsonl").read_text().splitlines()))
    if (profile[0] != run.config("profile", workers)
            or [r["sha256"] for r in profile[1:]] != sorted(gap)):
        raise ValueError("wrong default trial")
    data = native.inputs_for({r["sha256"]: True for r in profile[1:] if failed_selection(r)})
    with pinned.package(commit=run.COMMIT, source_sha256=run.SOURCE) as pkg:
        for mode in MODES:
            cfg = dict(run.config(mode, workers), selector_sha256=base.sha(Path(__file__)), cap=CAP)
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
        run_choices(args.output, args.workers)
