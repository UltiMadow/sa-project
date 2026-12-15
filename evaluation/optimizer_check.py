"""Separate process-level sensitivity check. Never merge these runs into the main table."""

import argparse
import json
import subprocess
import sys
from pathlib import Path

import z3

from loopinv.suites import dump
from loopinv.verify import RECOVER, solve
from . import reachability as run

CASE = "split_32_a"


def single(engine):
    import resource
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    if engine == "wmax":
        z3.set_param("opt.maxsat_engine", "wmax")
    case = next(c for c in run.load("aeval") if c["name"] == CASE)
    answer = solve(run.parse(case["spec"]), RECOVER, timeout_ms=run.TIMEOUT)
    print(json.dumps(answer))


def repeat(output):
    records = []
    for i in range(3):
        engines = ["default", "wmax"]
        for engine in engines if i % 2 == 0 else reversed(engines):
            process = subprocess.run([sys.executable, "-X", "faulthandler", "-m",
                                      "evaluation.optimizer_check", "--engine", engine],
                                     text=True, capture_output=True, timeout=20)
            if process.returncode:
                frame = "Z3_optimize_check" if "Z3_optimize_check" in process.stderr else process.stderr[-200:]
                answer = dict(status="ERROR", reason=frame)
            else:
                answer = json.loads(process.stdout)
            records.append(dict(repetition=i+1, backend=engine, exit_code=process.returncode, **answer))
            print(i+1, engine, answer["status"], answer["reason"], flush=True)
    dump(output / "optimizer-check.json", dict(case=CASE, z3=z3.get_version_string(), method=RECOVER,
                                               timeout_ms=run.TIMEOUT, runs=records))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--engine", choices=("default", "wmax"))
    parser.add_argument("--output-dir", type=Path, default=run.OUTPUT)
    args = parser.parse_args()
    if args.engine:
        single(args.engine)
    else:
        repeat(args.output_dir)
