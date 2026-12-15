"""Verify a loop, export a concrete error trace, or independently replay one."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from . import bmc
from .ice import Budget, SearchStopped
from .model import load_loop
from .synthesis import synthesize
from .trace import check_trace

BASE = "LoopInv"
RECOVER = "LoopInv (Trace Recovery)"
BMC = "Incremental BMC"
OPTIONS = dict(mode="adaptive-linear", strengthen=True, progress_per_fit=True, max_rounds=128,
               linear_limits_ms=(1000, 3000, 10000), linear_templates="both", derived_offsets=True,
               stage_policy="adaptive", property_candidates="both-fresh", modular="gcd-phase",
               affine="both", phase_equalities=True)


def summarize(loop, result) -> dict:
    invariant = getattr(result, "invariant", None)
    formula = "" if invariant is None else (" and ".join(c.display(loop.names) for c in invariant) or "True")
    trace = getattr(result, "trace", None)
    return dict(status=result.status, reason=result.reason, invariant=formula, trace=trace,
                rounds=getattr(result, "rounds", None), queries=sum(result.queries.values()),
                elapsed_ms=round(result.elapsed_ms, 3), replay_ms=round(getattr(result, "replay_ms", 0), 3),
                last_unsat=getattr(result, "last_unsat", None))


def solve(loop, method=RECOVER, *, timeout_ms=10000, max_depth=100):
    if method == BMC:
        result = bmc.check(loop, max_depth=max_depth, timeout_ms=timeout_ms)
    elif method in (BASE, RECOVER):
        result = synthesize(loop, **OPTIONS, timeout_ms=timeout_ms, recover_traces=method == RECOVER)
    else:
        raise ValueError(f"unknown method: {method}")
    return summarize(loop, result)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", type=Path)
    parser.add_argument("--timeout-ms", type=int, default=10000)
    parser.add_argument("--max-depth", type=int, default=100, help="inclusive BMC depth bound")
    action = parser.add_mutually_exclusive_group()
    action.add_argument("--method", choices=("recover", "bmc", "proof"), default="recover")
    action.add_argument("--check-trace", type=Path)
    parser.add_argument("--trace-out", type=Path, help="write only a verified error certificate")
    args = parser.parse_args(argv)
    if args.timeout_ms <= 0 or args.max_depth < 0:
        parser.error("invalid timeout or depth")
    if args.trace_out and (args.check_trace or args.trace_out.resolve() == args.input.resolve()):
        parser.error("choose a separate --trace-out for a search")
    try:
        loop = load_loop(args.input)
        if args.check_trace:
            trace = json.loads(args.check_trace.read_text(encoding="utf-8"))
            check_trace(loop, trace, Budget(args.timeout_ms))
            output = dict(status="VIOLATED", reason="verified error trace", depth=trace["depth"])
        else:
            method = {"recover": RECOVER, "bmc": BMC, "proof": BASE}[args.method]
            output = solve(loop, method, timeout_ms=args.timeout_ms, max_depth=args.max_depth)
            if args.trace_out and output["trace"] is not None:
                args.trace_out.write_text(json.dumps(output["trace"], indent=2) + "\n", encoding="utf-8")
    except (ValueError, OSError, SearchStopped) as exc:
        parser.error(str(exc))
    print(json.dumps(output, indent=2))


if __name__ == "__main__":
    main()
