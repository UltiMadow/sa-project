"""Re-run both methods on unresolved regression rows, without replacing any main result."""

import argparse
import csv
import json
import sys
from pathlib import Path

from loopinv import m41, verify
from loopinv.challenge import verify_proof
from loopinv.suites import dump
from . import history_run, pinned, reachability, scheduling, scheduling_report
from .piecewise_report import METHOD, check_attempt


def selected(root):
    config = json.loads((root/"config.json").read_text())
    cases = list(scheduling.inputs("regression"))
    want = json.loads(json.dumps(scheduling.settings("regression", cases, compare_piecewise=True)))
    if (config["csv_sha256"] != m41.digest(root/"results.csv")
            or any(config[k] != v for k, v in want.items())):
        raise ValueError("changed main comparison")
    with (root/"results.csv").open(encoding="utf-8") as f:
        keys = {(r["suite"], r["case"], r["coefficient"]) for r in csv.DictReader(f)
                if r["status"] in ("UNKNOWN", "ERROR")}
    labels = scheduling_report.references("regression", cases)
    sample = [c for c in cases if scheduling_report.key(c) in keys]
    if len(sample) != len(keys):
        raise ValueError("unknown regression input")
    return sample, labels, config["csv_sha256"]


def prove(job):
    """No interleaving or refutation. Only the phase option differs between runs."""
    loop = reachability.parse(job["spec"])
    result = verify.synthesize(loop, **verify.OPTIONS, timeout_ms=scheduling.TOTAL_MS,
                               piecewise=job["method"] == METHOD)
    return verify.summarize(loop, result)


def recheck(root, path, replay, proof_only=False):
    cases, labels, digest = selected(root)
    methods = ("proof", METHOD) if proof_only else tuple(scheduling.PIECEWISE_PROFILES)
    tasks = [(case, methods[(i+j)%2]) for i, case in enumerate(cases) for j in range(2)]
    if replay:
        record = json.loads(path.read_text())
    else:
        rows = []
        for case, method in tasks:
            if proof_only:
                job = dict(spec=case["spec"], method=method)
                result = history_run.isolate("evaluation.piecewise_recheck", job, timeout=20)
                r = dict(suite=case["suite"], case=case["name"], coefficient=case["coefficient"],
                         method=method, **result)
            else:
                r = scheduling.evaluate((case, method))
            rows.append(r)
            print(r["case"], r["coefficient"], r["method"], r["status"], r.get("elapsed_ms"), flush=True)
        record = dict(workers=1, timeout_ms=scheduling.TOTAL_MS, main_sha256=digest,
                      source_sha256=pinned.fingerprint(Path(m41.__file__).parent), rows=rows)
    if (record["workers"] != 1 or record["timeout_ms"] != scheduling.TOTAL_MS
            or record["main_sha256"] != digest):
        raise ValueError("invalid recheck settings")
    for row, (case, method) in zip(record["rows"], tasks, strict=True):
        key = scheduling_report.key(case)
        if key != (row["suite"], row["case"], row["coefficient"]) or row["method"] != method:
            raise ValueError("recheck results do not match selection")
        if proof_only:
            if row["status"] == "PROVED":
                if labels[key] != "PROVED" or not 0 <= row["elapsed_ms"] <= scheduling.TOTAL_MS:
                    raise ValueError("invalid proof-only result")
                verify_proof(reachability.parse(case["spec"]), row["invariant"])
            elif row["status"] not in ("UNKNOWN", "ERROR") or row.get("invariant"):
                raise ValueError("unexpected proof-only outcome")
            continue
        r = {k: row.get(k, "") for k in (*scheduling.FIELDS, "piecewise")}
        scheduling_report.validate(reachability.parse(case["spec"]), r, labels[key])
        if method == METHOD:
            check_attempt(r)
    if not replay:
        dump(path, record)


if __name__ == "__main__":
    if sys.argv[1:] == ["--worker"]:
        print(json.dumps(prove(json.load(sys.stdin))))
        raise SystemExit
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--results", type=Path, required=True)
    parser.add_argument("--replay", action="store_true")
    parser.add_argument("--proof-only", action="store_true", help="allow ICE the full 10 seconds, no BMC")
    args = parser.parse_args()
    name = "proof-only.json" if args.proof_only else "serial.json"
    recheck(args.results, args.results/name, args.replay, args.proof_only)
