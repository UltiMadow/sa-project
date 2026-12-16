"""Isolated 805-input CHC development comparison. One run per profile and digest."""

from __future__ import annotations

import argparse
import csv
import json
import os
import platform
import shutil
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from functools import partial
from pathlib import Path
from time import monotonic

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "build/chc26/layers"
ARCHIVE = ROOT / "benchmarks/chc26/layers"
METHODS = ("quadratic", "independent-q", "layered")
FIELDS = ("sha256", "method", "status", "elapsed_ms", "import_ms", "reason", "evidence", "certificate",
          "phase", "ice_ms", "queries", "rounds", "samples", "property_hit", "initial_fixed", "added_pairs")


def worker(method, package, path, limit):
    sys.path.insert(0, str(package.parent))
    from loopinv import verify
    from loopinv.chc import UnsupportedCHC, load_chc
    from loopinv.ice import Budget, SearchStopped
    if Path(verify.__file__).parent != package:
        raise RuntimeError("wrong solver version")
    budget = Budget(limit)
    try:
        program = load_chc(path, budget=budget)
        print(json.dumps(dict(import_ms=round((monotonic()-budget.started)*1000, 3))), flush=True)
        answer = verify.solve(program.loop, method, timeout_ms=budget.remaining_ms())
        status, cert, evidence = answer["status"], "", ""
        if status == "PROVED":
            cert = answer["invariant"]
            program.check_invariant(cert, budget)
            evidence = "rule-model"
        elif status == "VIOLATED":
            trace = answer["trace"]
            program.check_trace(trace, budget)
            cert = json.dumps(trace, separators=(",", ":"))
            evidence = "trace" if "states" in trace else "segments"
        budget.remaining_ms()
        return dict(status=status, reason=answer["reason"], certificate=cert, evidence=evidence,
                    **{k: answer[k] for k in FIELDS[8:] if k in answer})
    except UnsupportedCHC as exc:
        return dict(status="UNSUPPORTED", reason=str(exc))
    except SearchStopped as exc:
        return dict(status="UNKNOWN", reason=str(exc))


@contextmanager
def snapshot(method):
    from . import chc_baseline as base, pinned
    if method == "quadratic":
        with pinned.package(commit=base.COMMIT, source_sha256=base.SOURCE) as folder:
            yield folder
    else:
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp) / "loopinv"
            folder.mkdir()
            for path in (ROOT / "loopinv").glob("*.py"):
                shutil.copyfile(path, folder / path.name)
            if pinned.fingerprint(folder) != pinned.fingerprint(ROOT / "loopinv"):
                raise ValueError("solver changed during snapshot")
            yield folder


def evaluate(item, *, method, package):
    from . import chc_baseline as base
    h, raw = item
    with tempfile.TemporaryDirectory(prefix="chc-layers-") as tmp:
        path = Path(tmp) / "input.smt2"
        path.write_bytes(raw)
        cmd = ["prlimit", "--core=0", f"--as={base.LIMIT_AS}", "--", sys.executable,
               "-I", "-B", Path(__file__).resolve(), "--worker", method, package, path, str(base.LIMIT_MS)]
        # Use the original accounting for startup, timeouts and process errors.
        row = base.measure(cmd, "quadratic", path.parent)
    row["method"] = method
    row["reason"] = row["reason"].replace(str(package.parent), "<snapshot>").replace(str(ROOT), "<project>")
    return dict(sha256=h, **row)


def run(root, method, workers, resume=False):
    import z3
    from . import chc26, chc_baseline as base, pinned
    inputs = sorted(chc26.load_dev())
    if len(inputs) != 805 or len({h for h, _ in inputs}) != len(inputs):
        raise ValueError("unexpected development set")
    if method not in METHODS or not 1 <= workers <= os.cpu_count():
        raise ValueError("invalid profile or worker count")
    root.mkdir(parents=True, exist_ok=True)
    config, results = root/(method+".json"), root/(method+".csv")
    with snapshot(method) as package:
        settings = dict(method=method, solver_sha256=pinned.fingerprint(package),
                        runner_sha256=base.sha(Path(__file__)), timer_sha256=base.sha(Path(base.__file__)),
                        dev_sha256=chc26.PARTITIONS["dev"], upstream=chc26.src.REVISION,
                        timeout_ms=base.LIMIT_MS, address_space=base.LIMIT_AS, workers=workers,
                        cpus=os.cpu_count(), python=platform.python_version(), system=platform.platform(),
                        z3=z3.get_version_string(), z3_sha256=base.sha(Path(sys.executable).parent/"z3"))
        done = 0
        if resume and config.exists():
            if json.loads(config.read_text()) != settings:
                raise ValueError("resume requires identical sources and settings")
            if results.exists():
                with results.open(newline="") as f:
                    for r in csv.DictReader(f):
                        if (r["sha256"], r["method"]) != (inputs[done][0], method) or None in r.values():
                            raise ValueError("invalid partial results")
                        done += 1
        elif results.exists() or config.exists():
            raise FileExistsError("choose an empty directory or use --resume")
        else:
            config.write_text(json.dumps(settings, indent=2)+"\n")
        task = partial(evaluate, method=method, package=package)
        with results.open("a", newline="") as f, ThreadPoolExecutor(workers) as pool:
            writer = csv.DictWriter(f, FIELDS, lineterminator="\n")
            if not f.tell():
                writer.writeheader()
            start = monotonic()
            for i, row in enumerate(pool.map(task, inputs[done:]), done+1):
                writer.writerow(row)
                f.flush()
                if i % 100 == 0 or i == len(inputs):
                    print(method, i, "/", len(inputs), "elapsed", round(monotonic()-start, 1), flush=True)


if __name__ == "__main__":
    if sys.argv[1:2] == ["--worker"]:
        print(json.dumps(worker(sys.argv[2], Path(sys.argv[3]), Path(sys.argv[4]), int(sys.argv[5]))))
    else:
        parser = argparse.ArgumentParser(description=__doc__)
        parser.add_argument("--method", choices=METHODS)
        parser.add_argument("--output", type=Path, default=OUT)
        parser.add_argument("--workers", type=int, default=14)
        parser.add_argument("--resume", action="store_true")
        args = parser.parse_args()
        for method in (args.method,) if args.method else METHODS:
            run(args.output, method, args.workers, args.resume)
