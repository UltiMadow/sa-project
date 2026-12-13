"""Golem on three linear Horn clauses for a mathematical-integer loop."""

from __future__ import annotations

import argparse
import hashlib
import re
import shutil
import subprocess
import tarfile
import tempfile
import urllib.request
from pathlib import Path
from time import monotonic

import z3

from .model import Loop
from .spacer_benchmark import Run

BINARY = Path("build/b22/tools/golem")
VERSION = "0.10.0"
URL = ("https://github.com/usi-verification-and-security/golem/releases/download/"
       f"v{VERSION}/golem-x64-linux.tar.bz2")
ARCHIVE_SHA256 = "7eaf1e47aced08c8feff78300e4c6ec571e715b8ffa2178215a65b4f595dd32e"
EXECUTABLE_SHA256 = "594b6df14e92a47f342b6aede9d0e38bad2b32de207fb0d520f70195a7665d24"


def check_binary(path: Path) -> None:
    if hashlib.sha256(path.read_bytes()).hexdigest() != EXECUTABLE_SHA256:
        raise ValueError("Golem binary does not match the pinned Linux release")
    version = subprocess.check_output([str(path.resolve()), "--version"], timeout=5, text=True)
    if version.strip() != f"Golem {VERSION}":
        raise ValueError(f"unexpected Golem version: {version}")


def install(binary: Path, archive: Path | None = None) -> None:
    """Install one pinned file locally, leaving any existing binary untouched."""
    if binary.exists():
        check_binary(binary)
        return
    binary.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=binary.parent) as folder:
        if archive is None:
            archive = Path(folder) / "release.tar.bz2"
            with urllib.request.urlopen(URL, timeout=60) as response, archive.open("wb") as f:
                shutil.copyfileobj(response, f)
        if hashlib.sha256(archive.read_bytes()).hexdigest() != ARCHIVE_SHA256:
            raise ValueError("Golem archive SHA-256 mismatch")
        target = Path(folder) / "golem"
        with tarfile.open(archive, "r:bz2") as bundle:
            entry = bundle.getmember("golem")
            if not entry.isfile():
                raise ValueError("Golem release is missing its executable")
            with bundle.extractfile(entry) as program, target.open("wb") as f:
                shutil.copyfileobj(program, f)
        target.chmod(0o755)
        check_binary(target)
        target.replace(binary)


def horn(loop: Loop) -> str:
    # Use fresh, portable bound names even if a program uses SMT keywords.
    state = loop.state + loop.next_state
    args = tuple(z3.Int(f"v{i}") for i in range(len(state)))
    n = len(loop.state)
    inv = z3.Function("Inv", *([z3.IntSort()] * n), z3.BoolSort())
    now, after = inv(*loop.state), inv(*loop.next_state)
    rules = [
        (args[:n], z3.Implies(loop.precondition, now)),
        (args, z3.Implies(z3.And(now, loop.guard, loop.transition), after)),
        (args[:n], z3.Implies(z3.And(now, loop.exit_condition, z3.Not(loop.postcondition)), False)),
    ]
    lines = ["(set-logic HORN)", inv.sexpr()]
    for variables, body in rules:
        renamed = z3.substitute(body, *zip(state, args))
        lines.append(f"(assert {z3.ForAll(variables, renamed).sexpr()})")
    return "\n".join([*lines, "(check-sat)", ""])


def parse_answer(output: str) -> tuple[str, str, str]:
    answer, _, rest = output.strip().partition("\n")
    if answer == "unknown":
        return "UNKNOWN", "Golem returned unknown", ""
    marker = "Internal witness validation successful!"
    if answer not in ("sat", "unsat") or not rest.rstrip().endswith(marker):
        return "ERROR", "unvalidated Golem answer: " + " ".join(output.split())[:200], ""
    # CHC satisfiability means that a model interpreting Inv exists.
    if answer == "unsat":
        return "VIOLATED", "validated CHC refutation", ""
    model = rest.rstrip().removesuffix(marker).strip()
    if not (model.startswith("(") and model.endswith(")") and
            re.match(r"\(\s*define-fun\s+Inv\s", model[1:].strip())):
        return "ERROR", "missing Inv definition", ""
    definition = " ".join(model[1:-1].split())
    return "PROVED", "validated CHC model", definition


def solve(loop: Loop, binary: Path, case: str, k: int | None, timeout_ms: int) -> Run:
    if timeout_ms <= 0:
        raise ValueError("positive timeout required")
    with tempfile.TemporaryDirectory(prefix="b22-golem-") as folder:
        path = Path(folder) / "input.smt2"
        start = monotonic()
        path.write_text(horn(loop), encoding="utf-8")
        command = [str(binary.resolve()), "-l", "QF_LIA", "--engine", "spacer",
                   "--validate", "--print-witness", str(path)]
        try:
            process = subprocess.run(command, timeout=timeout_ms / 1000 - (monotonic() - start),
                                     capture_output=True, text=True, cwd=folder)
            if process.returncode:
                diagnostic = " ".join((process.stderr + process.stdout).split())[:200]
                status, reason, certificate = "ERROR", f"exit {process.returncode}: {diagnostic}", ""
            else:
                status, reason, certificate = parse_answer(process.stdout)
        except subprocess.TimeoutExpired:
            status, reason, certificate = "UNKNOWN", "Golem timed out", ""
        elapsed = (monotonic() - start) * 1000
        if elapsed > timeout_ms and status in ("PROVED", "VIOLATED"):
            status, reason, certificate = "UNKNOWN", "time budget exhausted", ""
    return Run(case, "unclassified", k, "golem", status, reason, elapsed, invariant=certificate)


def read_model(loop: Loop, definition: str) -> z3.BoolRef:
    names = [f"p{i}" for i in range(len(loop.names))]
    parsed = z3.parse_smt2_string(f"{definition}\n(assert (Inv {' '.join(names)}))",
                                  decls=dict(zip(names, loop.state)))
    if len(parsed) != 1:
        raise ValueError("expected one Inv application")
    return parsed[0]


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Set up the pinned Golem Linux x64 release")
    parser.add_argument("--archive", type=Path, help="install from a local release archive")
    args = parser.parse_args()
    install(BINARY, args.archive)
    print(f"Golem {VERSION} verified at {BINARY}")
