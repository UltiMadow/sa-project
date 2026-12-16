"""Check the CHC front end on the frozen development split. No test split option."""

import argparse
import csv
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from functools import partial
from multiprocessing import get_context
from pathlib import Path

from loopinv.chc import UnsupportedCHC, parse_chc
from loopinv.ice import SearchStopped
from loopinv.trace import program_digest
from loopinv.verify import BMC, solve

from .chc26 import load_dev


def smoke(program, text):
    """Short integration probes, not a performance measurement."""
    again = parse_chc(text)
    if program_digest(program.loop) != program_digest(again.loop):
        raise ValueError("unstable CHC certificate identity")
    results = {}
    for mode, field in ((BMC, "bmc"), ("quadratic", "ice_portfolio")):
        result = solve(program.loop, mode, timeout_ms=1000, max_depth=2)
        status = result["status"]
        if status == "PROVED":
            again.check_invariant(result["invariant"])
        elif status == "VIOLATED":
            again.check_trace(result["trace"])
        elif status != "UNKNOWN":
            raise ValueError(f"unexpected result: {status}")
        results[field] = status
    if {"PROVED", "VIOLATED"} <= set(results.values()):
        raise ValueError("conflicting checked answers")
    return results


def _inspect(item, *, probe):
    digest, raw = item
    text = raw.decode("utf-8")
    row = dict(sha256=digest)
    try:
        program = parse_chc(text)
    except UnsupportedCHC as exc:
        row.update(status="UNSUPPORTED", reason=str(exc))
    except SearchStopped as exc:
        row.update(status="UNKNOWN", reason=str(exc))
    else:
        info = program.describe()
        signatures = [loc["sorts"] for loc in info.get("locations", (info,))]
        row.update(status="IMPORTED", affine=int(info["affine_updates"]),
                   relations=len(signatures), pc=int(program.layout.tagged),
                   existential_steps=info["existential_steps"],
                   bool_slots=max(s.count("Bool") for s in signatures),
                   int_slots=max(s.count("Int") for s in signatures),
                   **info["clauses"])
        row.update({key + "_xor": value for key, value in program.checks.items()})
        if probe:
            row.update(smoke(program, text))
    return row


def inspect_dev(probe=False, workers=1):
    inspect = partial(_inspect, probe=probe)
    if workers == 1:
        yield from map(inspect, load_dev())
    else:
        # Keep Z3 contexts in separate processes and preserve the input order.
        with ProcessPoolExecutor(workers, mp_context=get_context("spawn")) as pool:
            yield from pool.map(inspect, load_dev())


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--smoke", action="store_true", help="also check small bounded searches and certificates")
    parser.add_argument("--workers", type=int, default=1)
    args = parser.parse_args()
    if args.workers < 1:
        parser.error("expected a positive worker count")
    rows = list(inspect_dev(args.smoke, args.workers))
    folder = Path("build/chc26")
    folder.mkdir(parents=True, exist_ok=True)
    output = folder / ("smoke-dev.csv" if args.smoke else "import-dev.csv")
    fields = ["sha256", "status", "reason", "init", "step", "bad", "affine",
              "relations", "pc", "existential_steps", "bool_slots", "int_slots",
              "init_xor", "step_xor", "bad_xor"]
    if args.smoke:
        fields.extend(("bmc", "ice_portfolio"))
    with output.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fields, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)
    print(f"{output} ({len(rows)} dev inputs)")
    print("with Boolean state", sum(row.get("bool_slots", 0) > 0 for row in rows))
    print("with program counter", sum(row.get("pc", 0) for row in rows))
    for field in ("status", "reason", "affine", "bmc", "ice_portfolio"):
        counts = Counter(row[field] for row in rows if field in row)
        if counts:
            print(field, dict(counts))


if __name__ == "__main__":
    main()
