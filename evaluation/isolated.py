"""Keep native solver exits from losing a multiprocessing pool result."""

import json
import subprocess
import sys
from time import monotonic

from loopinv import m41


def guarded(task, *, archive):
    item, method = task
    payload = json.dumps([item.split, item.name, item.spec, method, archive])
    started = monotonic()
    try:
        process = subprocess.run([sys.executable, "-m", "evaluation.isolated"], input=payload,
                                 text=True, capture_output=True, timeout=20)
        if process.returncode == 0:
            return json.loads(process.stdout)
        reason = f"process exit {process.returncode}: " + " ".join(
            (process.stderr + process.stdout).split())[-350:]
    except subprocess.TimeoutExpired:
        reason = "process watchdog expired"
    print(f"{item.name} {method} {reason}", file=sys.stderr, flush=True)
    return dict(split=item.split, case=item.name, profile=method, status="ERROR", reason=reason,
                elapsed_ms=round((monotonic()-started)*1000, 3), rounds=None, queries=None,
                last_unsat=None, replay_ms=None, invariant="", trace="")


if __name__ == "__main__":
    from .reachability import evaluate
    split, name, spec, method, archive = json.load(sys.stdin)
    task = m41.Input(split, name, "", "", spec), method
    print(json.dumps(evaluate(task, archive=archive)))
