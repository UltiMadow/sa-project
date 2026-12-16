"""Inspect, solve, or replay a single development input, including extended AE-VAL terms."""

import argparse
import json
from contextlib import nullcontext
from pathlib import Path

from loopinv.ice import SearchStopped
from loopinv.trace import check_trace
from . import history_run, isolated, pinned, reachability as run, scheduling

METHODS = {"proof": run.BASE, "recover": run.RECOVER, "bmc": run.BMC, "bmc-time": run.UNBOUNDED_DEPTH,
           "spacer": run.SPACER, "golem": run.GOLEM, **scheduling.PIECEWISE_PROFILES,
           **scheduling.PERIODIC_PROFILES}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("suite", choices=("deep", "aeval"))
    parser.add_argument("name")
    action = parser.add_mutually_exclusive_group()
    action.add_argument("--method", choices=METHODS, default="recover")
    action.add_argument("--show", action="store_true")
    action.add_argument("--check-trace", type=Path)
    parser.add_argument("--trace-out", type=Path)
    args = parser.parse_args(argv)
    case = next((c for c in run.load(args.suite) if c["name"] == args.name), None)
    if case is None:
        parser.error("unknown development case")
    if args.trace_out and (args.show or args.check_trace or args.method not in (
            "recover", "bmc", "bmc-time", *scheduling.PIECEWISE_PROFILES, "periodic")):
        parser.error("choose a trace-producing method")
    if args.show:
        print(json.dumps(case, indent=2))
        return
    if args.check_trace:
        try:
            trace = json.loads(args.check_trace.read_text(encoding="utf-8"))
            check_trace(run.parse(case["spec"]), trace)
        except (ValueError, OSError, SearchStopped) as exc:
            parser.error(str(exc))
        print(json.dumps(dict(status="VIOLATED", depth=trace["depth"])))
        return
    method = METHODS[args.method]
    if method == run.GOLEM:
        run.golem.check_binary(run.golem.BINARY)
    item = run.m41.Input(case["family"], args.name, "", "", case["spec"])
    manager = pinned.package("frozen_loopinv") if method == run.BASE else nullcontext()
    if args.method in scheduling.PIECEWISE_PROFILES or args.method in scheduling.PERIODIC_PROFILES:
        answer = history_run.isolate("evaluation.scheduling", dict(spec=case["spec"], method=args.method),
                                     timeout=20)
        answer.update(case=args.name, profile=method)
        trace = answer.pop("trace", None)
        raw = json.dumps(trace) if trace else ""
    else:
        with manager as folder:
            dispatch = isolated.guarded if args.suite == "aeval" else run.evaluate
            answer = dispatch((item, method), archive=str(folder.parent) if folder else None)
        raw = answer.pop("trace")
    if raw:
        answer["depth"] = json.loads(raw)["depth"]
        if args.trace_out:
            args.trace_out.write_text(raw + "\n", encoding="utf-8")
            answer["certificate"] = str(args.trace_out)
    print(json.dumps(answer, indent=2))
    if answer["status"] == "ERROR":
        raise SystemExit(1)


if __name__ == "__main__":
    main()
