"""Process-isolated, end-to-end CHC-COMP LIA-Lin development comparison."""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import os
import platform
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from time import monotonic

COMMIT = "3ccf16889587e2351b7a2ba9a7269b09cd867780"
SOURCE = "9fa0055d61044b2dfb4f2fb8c3a2d27f6e067e51232a87442b1c5cb064861840"
METHODS = ("quadratic", "spacer", "golem", "ice-dt")
LIMIT_MS = 10000
LIMIT_AS = 1024 ** 3
ROUNDS = 128
ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "build/chc26/baseline"
FIELDS = ("sha256", "method", "status", "elapsed_ms", "import_ms", "reason", "evidence", "certificate")


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def worker(method, package, path):
    # Executed in isolated Python with an archived package and an anonymous input.
    sys.path.insert(0, str(package.parent))
    from loopinv import ice_dt, verify
    from loopinv.chc import UnsupportedCHC, load_chc
    from loopinv.ice import Budget, SearchStopped
    if Path(verify.__file__).parent != package:
        raise RuntimeError("unexpected solver package")
    budget = Budget(LIMIT_MS)
    try:
        p = load_chc(path, budget=budget)
        print(json.dumps(dict(import_ms=round(1000 * (monotonic() - budget.started), 3))), flush=True)
        if method == "ice-dt":
            answer = ice_dt.solve(p.loop, "", None, budget.remaining_ms(), ROUNDS)
            status, reason = answer.status, answer.reason
            certificate = answer.invariant
        elif method == "quadratic":
            answer = verify.solve(p.loop, method, timeout_ms=budget.remaining_ms())
            status, reason = answer["status"], answer["reason"]
            certificate = answer["invariant"] if status == "PROVED" else answer["trace"]
        else:
            raise ValueError(method)
        evidence = ""
        if status == "PROVED":
            p.check_invariant(certificate, budget)
            evidence = "rule-model"
        elif status == "VIOLATED":
            p.check_trace(certificate, budget)
            evidence = "trace" if "states" in certificate else "segments"
            certificate = json.dumps(certificate, separators=(",", ":"))
        budget.remaining_ms()
        return dict(status=status, reason=reason, evidence=evidence, certificate=certificate or "")
    except UnsupportedCHC as exc:
        return dict(status="UNSUPPORTED", reason=str(exc))
    except SearchStopped as exc:
        return dict(status="UNKNOWN", reason=str(exc))


def native(method, output):
    lines = [line.strip() for line in output.splitlines() if line.strip()]
    if lines == ["unknown"]:
        return dict(status="UNKNOWN", reason="native unknown")
    if method == "golem":
        if lines[1:] != ["Internal witness validation successful!"]:
            return dict(status="ERROR", reason="unvalidated Golem response: " + " ".join(lines)[:180])
        lines = lines[:1]
    if lines not in (["sat"], ["unsat"]):
        return dict(status="ERROR", reason="unexpected response: " + " ".join(lines)[:180])
    return dict(status="PROVED" if lines == ["sat"] else "VIOLATED", reason=lines[0],
                evidence="golem-validated" if method == "golem" else "native-answer")


def command(method, package, path, z3_bin, golem_bin):
    if method == "spacer":
        cmd = [z3_bin, "fp.engine=spacer", path]
    elif method == "golem":
        cmd = [golem_bin, "-l", "QF_LIA", "--engine", "spacer", "--validate", path]
    elif method in ("ice-dt", "quadratic"):
        cmd = [sys.executable, "-I", "-B", Path(__file__).resolve(), "--worker", method, package, path]
    else:
        raise ValueError(method)
    return ["prlimit", "--core=0", f"--as={LIMIT_AS}", "--", *cmd]


def measure(cmd, method, cwd):
    start = monotonic()
    try:
        result = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                cwd=cwd, timeout=LIMIT_MS/1000, stdin=subprocess.DEVNULL)
        elapsed = (monotonic() - start)*1000
        raw, code = result.stdout, result.returncode
        error = result.stderr.decode(errors="replace")
    except subprocess.TimeoutExpired as exc:
        raw, code, error, elapsed = exc.stdout or b"", None, "", LIMIT_MS

    data = raw.decode(errors="replace").strip()
    info = {}
    if method in ("quadratic", "ice-dt") and data.startswith('{"import_ms":'):
        line, _, data = data.partition("\n")
        if line.endswith("}"):
            info = json.loads(line)
    if code is None or elapsed > LIMIT_MS:
        outcome = dict(status="TIMEOUT", reason="wall time limit")
    elif code:
        diagnostic = " ".join((error + " " + data).split())[-240:].replace(str(cwd), "<tmp>")
        outcome = dict(status="ERROR", reason=f"exit {code}: {diagnostic}")
    elif method in ("spacer", "golem"):
        outcome = native(method, data)
    else:
        try:
            outcome = json.loads(data)
        except json.JSONDecodeError:
            outcome = dict(status="ERROR", reason="invalid worker response")
    return dict(method=method, elapsed_ms=round(min(elapsed, LIMIT_MS), 3), **info, **outcome)


def evaluate(job, *, package, z3_bin, golem_bin):
    digest, raw, method = job
    with tempfile.TemporaryDirectory(prefix="chc-dev-") as folder:
        path = Path(folder) / "input.smt2"
        path.write_bytes(raw)
        cmd = command(method, package, path, z3_bin, golem_bin)
        row = measure(cmd, method, path.parent)
    return dict(sha256=digest, **row)


def jobs(inputs):
    # Interleave independent inputs and rotate method order in each block.
    # A fixed hash order avoids long runs from one source family.
    ordered = sorted(inputs)
    for block in range(len(METHODS)):
        for i, (digest, raw) in enumerate(ordered):
            yield digest, raw, METHODS[(i + block) % len(METHODS)]


def run(folder, workers, resume=False):
    from functools import partial
    import z3
    from loopinv import golem
    from . import chc26, pinned
    inputs = list(chc26.load_dev())
    if len(inputs) != 805 or len({h for h, _ in inputs}) != 805:
        raise ValueError("unexpected development inventory")
    z3_bin = Path(sys.executable).parent / "z3"
    golem_bin = (ROOT / golem.BINARY).resolve()
    golem.check_binary(golem_bin)
    version = subprocess.check_output([z3_bin, "-version"], text=True).strip()
    if z3.get_version_string() not in version:
        raise ValueError("mismatched Z3 versions")
    config = dict(commit=COMMIT, solver_sha256=SOURCE, runner_sha256=sha(Path(__file__)),
                  dev_sha256=chc26.PARTITIONS["dev"], upstream=chc26.src.REVISION,
                  methods=list(METHODS), timeout_ms=LIMIT_MS, address_space=LIMIT_AS,
                  workers=workers, cpus=os.cpu_count(), python=platform.python_version(),
                  system=platform.platform(), z3=version, z3_sha256=sha(z3_bin),
                  golem=golem.VERSION, golem_sha256=sha(golem_bin), ice_dt_rounds=ROUNDS)
    folder.mkdir(parents=True, exist_ok=True)
    manifest = folder / "config.json"
    results = folder / "results.csv"
    tasks = list(jobs(inputs))
    completed = 0
    if resume:
        if json.loads(manifest.read_text()) != config:
            raise ValueError("cannot resume a different experiment")
        with results.open(encoding="utf-8") as f:
            for i, row in enumerate(csv.DictReader(f)):
                if ((row["sha256"], row["method"]) != (tasks[i][0], tasks[i][2])
                        or row["certificate"] is None):
                    raise ValueError("invalid partial results")
                completed += 1
    elif manifest.exists() or results.exists():
        raise FileExistsError("choose an empty output folder or use --resume")
    else:
        manifest.write_text(json.dumps(config, indent=2) + "\n")
    with pinned.package(commit=COMMIT, source_sha256=SOURCE) as package:
        task = partial(evaluate, package=package, z3_bin=z3_bin, golem_bin=golem_bin)
        with results.open("a", encoding="utf-8", newline="") as f, ThreadPoolExecutor(workers) as pool:
            writer = csv.DictWriter(f, FIELDS, lineterminator="\n")
            if not completed and not f.tell():
                writer.writeheader()
            started = monotonic()
            for i, row in enumerate(pool.map(task, tasks[completed:]), completed + 1):
                writer.writerow(row)
                f.flush()
                if i % 200 == 0 or i == len(tasks):
                    print(i, "/", len(tasks), "elapsed", round(monotonic()-started, 1), flush=True)


if __name__ == "__main__":
    if sys.argv[1:2] == ["--worker"]:
        print(json.dumps(worker(sys.argv[2], Path(sys.argv[3]), Path(sys.argv[4]))))
    else:
        parser = argparse.ArgumentParser(description=__doc__)
        parser.add_argument("--workers", type=int, default=14)
        parser.add_argument("--output", type=Path, default=OUT)
        parser.add_argument("--resume", action="store_true")
        args = parser.parse_args()
        if args.workers < 1:
            parser.error("workers must be positive")
        run(args.output, args.workers, args.resume)
