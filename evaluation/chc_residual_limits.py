"""Cross two round caps with two time caps, only on the mixed development gap."""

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

if __name__ == "__main__" and sys.argv[1:2] == ["--worker"]:
    # Match the frozen profile worker's import order. Only the round limit changes.
    sys.path[:0] = [str(Path(sys.argv[3]).parent), str(Path(__file__).resolve().parent)]
    import chc_residual as run
    from loopinv import verify
    verify.OPTIONS["max_rounds"] = 512
    run.worker("long" if sys.argv[2] == "both" else "rounds",
               Path(sys.argv[3]), Path(sys.argv[4]), int(sys.argv[5]))
    sys.exit(0)

from . import chc_baseline as base, chc_native_gap, chc_residual as run, pinned

MODES = ("rounds", "both")


def config(mode, workers):
    return dict(run.config(mode, workers), wrapper_sha256=base.sha(Path(__file__)), rounds=512)


def job(item, *, package, mode, worker=__file__):
    h, raw = item
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp)/"input.smt2"
        path.write_bytes(raw)
        cmd = ["prlimit", "--core=0", f"--as={base.LIMIT_AS}", "--", sys.executable, "-I", "-B",
               Path(worker).resolve(), "--worker", mode, package, path, str(base.LIMIT_MS)]
        start = monotonic()
        try:
            proc = subprocess.run(cmd, cwd=tmp, capture_output=True, timeout=base.LIMIT_MS/1000)
            elapsed = (monotonic()-start)*1000
            if proc.returncode:
                raise RuntimeError(proc.stderr.decode()[-750:])
            output = proc.stdout
        except subprocess.TimeoutExpired as exc:
            output, elapsed = exc.stdout or b"", base.LIMIT_MS
    row = dict(sha256=h, mode=mode, elapsed_ms=round(min(base.LIMIT_MS, elapsed), 3), attempts=[])
    for line in output.splitlines():
        if line.startswith(b"{") and line.endswith(b"}"):
            event = json.loads(line)
            if "attempt" in event:
                row["attempts"].append(event.pop("attempt"))
            row.update(event)
    if "fallback_start" in row:
        row["fallback_ms"] = round(max(0, row["elapsed_ms"]-(row.pop("fallback_start")-start)*1000), 3)
    if row.get("status") == "CONFLICT":
        raise ValueError(f"unexpected decision {h}")
    if elapsed >= base.LIMIT_MS:
        row["status"] = "TIMEOUT"
        row.pop("certificate", None)
    if not row.get("status"):
        raise ValueError("missing result")
    return row


def measure(folder, workers):
    gap, meta, *_ = run.cohort()
    inputs = chc_native_gap.inputs_for({h: gap[h] for h in gap if meta[h]["shape"] == "mixed"})
    if not 1 <= workers <= len(os.sched_getaffinity(0)):
        raise ValueError("invalid worker count")
    folder.mkdir(exist_ok=True, parents=True)
    with pinned.package(commit=run.COMMIT, source_sha256=run.SOURCE) as package:
        for mode in MODES:
            with (folder/(mode+".jsonl")).open("x") as f, ThreadPoolExecutor(workers) as pool:
                print(json.dumps(config(mode, workers)), file=f, flush=True)
                counts = Counter()
                for row in pool.map(partial(job, package=package, mode=mode), sorted(inputs.items())):
                    print(json.dumps(row, separators=(",", ":")), file=f, flush=True)
                    counts[row["status"]] += 1
                print(mode, dict(counts), flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=run.OUT)
    parser.add_argument("--workers", type=int, default=14)
    args = parser.parse_args()
    measure(args.output, args.workers)
