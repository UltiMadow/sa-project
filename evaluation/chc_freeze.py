"""Check the CHC release offline. Only the two synthetic demos may be solved."""
import argparse
from contextlib import contextmanager
import hashlib
from importlib.metadata import version
import json
import os
from pathlib import Path
import platform
import subprocess
import sys

from . import pinned

ROOT = Path(__file__).resolve().parents[1]
MANIFEST = ROOT / "docs/chc26-review/freeze.json"
TAG = "m14.5-frozen"
COMMIT = "a3b65f176905661d0b7afd9f1a46827dd77e4e1c"
METHOD = "context-steady"
SOURCE = "87a8705e91516bf9edda870262011f46625a06836848cb30366330ae26ca6f5e"
COMPARISON = [METHOD, "spacer", "golem-spacer", "eldarica", "ice-dt"]
DEV_ONLY = ["quadratic-chc", "sampled-hull", "early-hull", "context-flow", "context-split",
            "context-axis", "context-affine", "Incremental BMC"]


def digest(path, expected):
    if hashlib.sha256(path.read_bytes()).hexdigest() != expected:
        raise ValueError(f"unexpected digest for {path}")


def validate(plan):
    expected = dict(name="LoopInv", tag=TAG, commit=COMMIT, method=METHOD, source_sha256=SOURCE)
    if plan["release"] != expected or plan["comparison"] != COMPARISON:
        raise ValueError("unexpected release or comparison methods")
    if plan["budget"] != dict(cpus=list(range(8)), cpus_per_run=1, limit_ms=10000,
                              limit_as=1073741824, par2_ms=20000):
        raise ValueError("unexpected resource budget")
    if plan["development_only"] != DEV_ONLY:
        raise ValueError("unexpected development matrix")
    # Compare metadata only. This check never opens benchmark input files.
    path = ROOT / "benchmarks/chc26/manifest.json"
    cohort = plan["cohort"]
    digest(path, cohort["manifest_sha256"])
    archive = json.loads(path.read_text())
    if cohort["revision"] != archive["revision"]:
        raise ValueError("different upstream revision")
    for split, stats in archive["splits"].items():
        if cohort[split] != dict(size=stats["inputs"], groups=stats["groups"],
                                 sha256=archive["files"][split + ".set"]):
            raise ValueError(f"different metadata for {split}")


def read_plan():
    plan = json.loads(MANIFEST.read_text())
    validate(plan)
    for name, sha in plan["worker_sha256"].items():
        digest(ROOT / name, sha)
    for name in ("steady-context", "paced-context", "handoff-context"):
        cfg = json.loads((ROOT / "benchmarks/chc26" / name / "config.json").read_text())
        if cfg["source"][METHOD] != SOURCE or cfg["dev"] != plan["cohort"]["dev"]["sha256"]:
            raise ValueError(f"archived control differs in {name}")
    return plan


@contextmanager
def package():
    commit = subprocess.check_output(
        ["git", "rev-parse", "--verify", f"refs/tags/{TAG}^{{commit}}"], cwd=ROOT, text=True
    ).strip()
    if commit != COMMIT:
        raise ValueError(f"{TAG} does not point to {COMMIT}")
    with pinned.package(commit=COMMIT, source_sha256=SOURCE) as folder:
        yield folder


def check_tools(plan):
    env = plan["environment"]
    if platform.python_version() != env["python"] or any(
            version(p) != v for p, v in env["dependencies"].items()):
        raise ValueError("different Python environment")
    if not set(plan["budget"]["cpus"]) <= os.sched_getaffinity(0):
        raise ValueError("required logical CPUs unavailable")
    tools = plan["tools"]
    for name, path in (("spacer", Path(sys.executable).parent / "z3"),
                       ("golem", ROOT / "build/b22/tools/golem"),
                       ("eldarica", ROOT / "build/chc26/strong-tools/eld")):
        digest(path, tools[name]["sha256"])
    ice = tools["ice_dt"]
    with pinned.package(commit=ice["commit"], source_sha256=ice["source_sha256"]):
        pass
    print("Verified Python dependencies, CPU availability, baseline binaries and ICE-DT source")


def smoke(folder, budget):
    for suffix, expected in (("safe", "PROVED"), ("bug", "VIOLATED")):
        path = ROOT / f"benchmarks/synthetic-polynomial/inputs/odd-2-shear-{suffix}.smt2"
        cmd = ["prlimit", "--core=0", f"--as={budget['limit_as']}", "--",
               sys.executable, "-I", "-B", ROOT / "evaluation/chc_layers.py", "--worker",
               METHOD, folder, path, str(budget["limit_ms"])]
        output = subprocess.check_output(cmd, cwd=folder.parent, text=True,
                                         timeout=budget["limit_ms"] / 1000)
        result = json.loads(output.splitlines()[-1])
        if result["status"] != expected or not result["certificate"]:
            raise ValueError(f"unexpected demo result for {path.name}")
        print(path.name, expected, result["evidence"])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tools", action="store_true", help="check local benchmark dependencies")
    parser.add_argument("--smoke", action="store_true", help="check two synthetic examples")
    args = parser.parse_args()
    plan = read_plan()
    with package() as folder:
        print("Verified", TAG, COMMIT, METHOD, SOURCE)
        if args.tools:
            check_tools(plan)
        if args.smoke:
            smoke(folder, plan["budget"])


if __name__ == "__main__":
    main()
