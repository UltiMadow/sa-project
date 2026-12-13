"""B2.2 additional baselines on exactly the frozen B2 development families."""

from __future__ import annotations

import argparse
import csv
import hashlib
import platform
from collections import Counter
from dataclasses import asdict, fields, replace
from functools import partial
from multiprocessing import get_context
from pathlib import Path

import z3

from . import golem
from .benchmark import read_manifest
from .lam4inv import B2
from .model import parse_loop
from .shear import Shear, generate_verified
from .spacer_benchmark import Run
from .suites import dump

MANIFEST = B2 / "b2-dev.json"
ADDED = ("golem", "ice-dt")
SENSITIVITY = "ice-dt-time"
OUTPUT = Path("build/b22")
TIMEOUT_MS = 10000
MAX_ROUNDS = 128


def inputs(case: dict, coefficients: list[int]):
    yield None, parse_loop(case["spec"])
    if "original_only" not in case:
        for k in coefficients:
            shear = Shear(case["target"], case["source"], k, case["new_name"])
            checked = generate_verified(case["spec"], shear)
            yield k, checked.variant


def evaluate(case: dict, *, coefficients: list[int], method: str, binary: Path,
             timeout_ms: int) -> list[Run]:
    results = []
    for k, loop in inputs(case, coefficients):
        if method == "golem":
            row = golem.solve(loop, binary, case["name"], k, timeout_ms)
        elif method in ("ice-dt", SENSITIVITY):
            from .ice_dt import solve
            cap = None if method == SENSITIVITY else MAX_ROUNDS
            row = replace(solve(loop, case["name"], k, timeout_ms, cap), method=method)
        else:
            raise ValueError(method)
        results.append(row)
    return results


def run(method: str, directory: Path, workers: int, binary: Path = golem.BINARY,
        timeout_ms: int = TIMEOUT_MS) -> None:
    if method not in (*ADDED, SENSITIVITY) or workers < 1 or timeout_ms < 1:
        raise ValueError("invalid method, workers or time limit")
    if method == "golem":
        golem.check_binary(binary)
    coefficients, cases = read_manifest(MANIFEST)
    worker = partial(evaluate, coefficients=coefficients, method=method,
                     binary=binary, timeout_ms=timeout_ms)
    output = directory / method
    output.mkdir(parents=True, exist_ok=True)
    counts = Counter()
    partial_path = output / "results.partial.csv"
    with partial_path.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=[field.name for field in fields(Run)], lineterminator="\n")
        writer.writeheader()
        with get_context("spawn").Pool(workers, maxtasksperchild=1) as pool:
            for i, family in enumerate(pool.imap(worker, cases), 1):
                for row in family:
                    counts[row.status] += 1
                    writer.writerow(dict(asdict(row), elapsed_ms=f"{row.elapsed_ms:.3f}"))
                f.flush()
                if i % 10 == 0 or i == len(cases):
                    print(method, i, "/", len(cases), dict(counts), flush=True)
    config = dict(method=method, timeout_ms=timeout_ms, workers=workers,
                  python=platform.python_version(), z3=z3.get_version_string(),
                  manifest_sha256=hashlib.sha256(MANIFEST.read_bytes()).hexdigest(),
                  csv_sha256=hashlib.sha256(partial_path.read_bytes()).hexdigest())
    if method == "golem":
        config.update(version=golem.VERSION, binary_sha256=golem.EXECUTABLE_SHA256,
                      engine="spacer", logic="QF_LIA", validate=True)
    else:
        config.update(algorithm="ICE-DT-penalty", max_rounds=None if method == SENSITIVITY else MAX_ROUNDS,
                      teacher_bounds=[2, 5, 10, None])
    partial_path.replace(output / "results.csv")
    dump(output / "config.json", config)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("method", choices=(*ADDED, SENSITIVITY))
    parser.add_argument("--output-dir", type=Path, default=OUTPUT)
    parser.add_argument("--workers", type=int, default=8)
    parser.add_argument("--golem", type=Path, default=golem.BINARY)
    parser.add_argument("--timeout-ms", type=int, default=TIMEOUT_MS)
    args = parser.parse_args()
    run(args.method, args.output_dir, args.workers, args.golem, args.timeout_ms)
