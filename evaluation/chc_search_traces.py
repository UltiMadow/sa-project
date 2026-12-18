"""Matched diagnostic runs of frozen A on fluctuating development inputs only."""

import argparse
from concurrent.futures import ThreadPoolExecutor
import csv
import json
from pathlib import Path
import subprocess
import sys
import tempfile
from time import monotonic

from . import chc26, chc_baseline as base, chc_layers, pinned
from .chc_shared_budget import A, A_COMMIT, A_SOURCE, METHODS, ARCHIVE as PRIOR

OUT = chc_layers.ROOT / "build/chc26/search-traces"
ARCHIVE = chc_layers.ROOT / "benchmarks/chc26/search-traces"
PROBE = Path(__file__).with_name("chc_search_probe.py")


def fluctuates(row):
    return (len({row[m] for m in METHODS}) > 1
            or any(row[m+"_repeats"] not in ("", "3") for m in METHODS))


def cohort():
    with (PRIOR/"comparison.csv").open() as f:
        rows = list(csv.DictReader(f))
    dev = dict(chc26.load_dev())
    if len(rows) != len(dev) or len(dev) != 805 or {r["sha256"] for r in rows} != dev.keys():
        raise ValueError("wrong development population")
    return {r["sha256"]: dev[r["sha256"]] for r in rows if fluctuates(r)}


def decode(raw, elapsed, expired):
    # A killed worker may have written only part of the last event.
    lines = raw.split(b"\n")
    if lines[-1] and not expired:
        raise ValueError("partial trace")
    events = [json.loads(line) for line in lines[:-1]]
    answer = events.pop()["answer"] if events and "answer" in events[-1] else {}
    if expired or elapsed > base.LIMIT_MS:
        answer = dict(status="TIMEOUT", reason="wall time limit")
    if not events or "import_ms" not in events[0] or "status" not in answer:
        raise ValueError("incomplete trace")
    return dict(elapsed_ms=round(min(elapsed, base.LIMIT_MS), 3),
                events=events[1:], **events[0], **answer)


def probe(item, pkg, prefix):
    h, raw = item
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp)/"input.smt2"
        path.write_bytes(raw)
        cmd = ["prlimit", "--core=0", f"--as={base.LIMIT_AS}", "--", sys.executable,
               "-I", "-B", PROBE, pkg, path, str(base.LIMIT_MS), str(prefix)]
        start = monotonic()
        try:
            proc = subprocess.run(cmd, stdout=subprocess.PIPE, check=True, cwd=tmp,
                                  stdin=subprocess.DEVNULL, timeout=base.LIMIT_MS/1000)
            result = decode(proc.stdout, (monotonic()-start)*1000, False)
        except subprocess.TimeoutExpired as exc:
            result = decode(exc.stdout or b"", base.LIMIT_MS, True)
    return dict(sha256=h, **result)


# Fixed round interventions apply only to layered, single-pass searches.
CAPS = {"f1529bb0": 40, "0fbbf953": 20, "297dc4b9": 100}


def schedule(ids):
    focus = [h for h in ids if h[:8] in CAPS]
    if len(ids) != 7 or len(focus) != 3:
        raise ValueError("expected the archived fluctuation set")
    for i in range(1, 11):
        order = ids[i % 7:] + ids[:i % 7]
        yield "trace", i, [(h, 0) for h in order]
        if i in (1, 4, 7, 10):
            yield "plain", (i+2)//3, [(h, 0) for h in order[::-1]]
    for i in range(1, 6):
        yield "fixed", i, [(h, CAPS[h[:8]] + (i+j)%2) for j in (0, 1) for h in focus]
    for i in range(1, 3):
        for h in focus if i == 1 else reversed(focus):
            yield "serial", i, [(h, 0)]


def run(out):
    import platform
    import z3
    inputs = cohort()
    out.mkdir(parents=True, exist_ok=True)
    cfg = dict(commit=A_COMMIT, solver_sha256=A_SOURCE, method=A, timeout_ms=base.LIMIT_MS,
               address_space=base.LIMIT_AS, slots=7, python=platform.python_version(),
               z3=z3.get_version_string(), probe=base.sha(PROBE), runner=base.sha(Path(__file__)),
               comparison=base.sha(PRIOR/"comparison.csv"), worker=base.sha(Path(chc_layers.__file__)))
    with (pinned.package(commit=A_COMMIT, source_sha256=A_SOURCE) as pkg,
          ThreadPoolExecutor(cfg["slots"]) as pool, (out/"runs.jsonl").open("x") as f):
        (out/"settings.json").write_text(json.dumps(cfg, indent=2)+"\n")
        for mode, i, jobs in schedule(sorted(inputs)):
            def run_one(job):
                h, prefix = job
                item = h, inputs[h]
                if mode == "plain":
                    row = chc_layers.evaluate(item, method=A, package=pkg)
                else:
                    row = probe(item, pkg, prefix)
                return dict(mode=mode, trial=i, prefix=prefix, **row)

            for row in pool.map(run_one, jobs):
                print(json.dumps(row, separators=(",", ":")), file=f, flush=True)
            print(mode, i, flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=OUT)
    run(parser.parse_args().output)
