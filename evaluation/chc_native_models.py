"""Export native witnesses for the two archived external proof sets, dev only."""

import argparse
import json
import subprocess
import sys
import tempfile
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from functools import partial
from pathlib import Path

from . import chc_baseline as base, chc_native_gap as run, chc_report as old

EXTERNAL = ("spacer", "golem")


def jobs(gap):
    return [(h, m) for h in sorted(gap) for m in EXTERNAL if m in gap[h].split("+")]


def export(job, *, inputs, binaries):
    h, method = job
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "input.smt2"
        path.write_bytes(inputs[h])
        cmd = base.command(method, None, path, *binaries)
        cmd.insert(-1, "-model" if method == "spacer" else "--print-witness")
        try:
            result = subprocess.run(cmd, cwd=tmp, capture_output=True, text=True, timeout=base.LIMIT_MS/1000)
        except subprocess.TimeoutExpired:
            return dict(status="TIMEOUT")
    out = result.stdout.strip()
    if out.startswith("unsat"):
        raise ValueError(f"conflicting answer on {h}")
    if result.returncode or not out.startswith("sat"):
        return dict(status="UNAVAILABLE")
    if method == "golem":
        marker = "Internal witness validation successful!"
        if not out.endswith(marker):
            return dict(status="UNVALIDATED")
        out = out[:-len(marker)].strip()
    model = out[3:].strip()
    if not model.startswith("(") or not model.endswith(")"):
        return dict(status="UNAVAILABLE")
    return dict(status="EXPORTED", model=model[1:-1].strip())


def config(workers):
    data = json.loads((old.ARCHIVE / "config.json").read_text())
    return dict(workers=workers, runner_sha256=base.sha(Path(__file__)),
                **{k: data[k] for k in ("address_space", "timeout_ms", "z3_sha256", "golem_sha256")})


def collect(folder, workers):
    from loopinv import golem
    gap, *_ = run.cohort()
    cfg = config(workers)
    binaries = (Path(sys.executable).parent/"z3", base.ROOT/golem.BINARY)
    if [base.sha(path) for path in binaries] != [cfg["z3_sha256"], cfg["golem_sha256"]]:
        raise ValueError("use the pinned baseline binaries")
    task = partial(export, inputs=run.inputs_for(gap), binaries=binaries)
    folder.mkdir(parents=True, exist_ok=True)
    todo = jobs(gap)
    with (folder/"models.jsonl").open("x") as f, ThreadPoolExecutor(workers) as pool:
        print(json.dumps(cfg), file=f)
        counts = Counter()
        for (h, method), result in zip(todo, pool.map(task, todo), strict=True):
            counts[method, result["status"]] += 1
            print(json.dumps(dict(sha256=h, method=method, **result)), file=f, flush=True)
        print(dict(counts))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=run.OUT)
    parser.add_argument("--workers", type=int, default=14)
    args = parser.parse_args()
    collect(args.output, args.workers)
