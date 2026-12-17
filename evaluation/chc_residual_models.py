"""Offline whole-clause ablations on independently checked development witnesses."""

import json
import sys
from functools import partial
from multiprocessing import get_context
from pathlib import Path

import z3

from . import chc_residual as run, chc_native_gap as native, chc_native_check as check, pinned

TAGS = ("bool_only", "many_bits", "many_comparisons", "large_support", "excluded_value")


def tags(expr):
    from loopinv.relational import nodes, symbols
    result = set()
    support = symbols(expr)
    nbits = sum(z3.is_bool(x) for x in support)
    if nbits >= 2:
        result.add("bool_only" if nbits == len(support) else "many_bits")

    def arithmetic(t):
        raw = t.arg(0) if z3.is_not(t) else t
        return (z3.is_app(raw) and raw.num_args() == 2 and z3.is_int(raw.arg(0)) and z3.is_bool(raw)
                and any(z3.is_int(x) for x in symbols(raw)))

    for term in nodes([expr]):
        if z3.is_or(term) and sum(bool(arithmetic(t)) for t in term.children()) >= 2:
            result.add("many_comparisons")
        if arithmetic(term):
            if sum(z3.is_int(x) for x in symbols(term)) >= 3:
                result.add("large_support")
            if z3.is_not(term) and z3.is_eq(term.arg(0)):
                result.add("excluded_value")
    return result


def checked_exports(gap):
    archive = native.ARCHIVE
    checked = json.loads((archive/"checks.json").read_text())
    result = {h: {} for h in gap}
    for row in list(map(json.loads, (archive/"models.jsonl").read_text().splitlines()))[1:]:
        h, m = row["sha256"], row["method"]
        if h in result:
            item = checked[h][m]
            if item["status"] == "CHECKED" and item["original"] == "pass":
                result[h][m] = row["model"]
    return result


def one(item, *, package):
    sys.path.insert(0, str(package.parent))
    from loopinv import chc, ice
    if Path(chc.__file__).parent != package:
        raise ValueError("wrong frozen checker")
    h, raw, exports, certificates = item
    program = chc.parse_chc(raw.decode(), timeout_ms=30000)
    for cert in certificates:
        program.check_invariant(cert, ice.Budget(30000))
    result = {}
    for m, text in exports.items():
        model = check.terms(program, text)
        marked = {rel: (params, [(c, tags(c)) for c, _ in clauses])
                  for rel, (params, clauses) in model.items()}
        if check.first_failure(program, marked, ice.Budget(30000)):
            raise ValueError(f"failed full model replay {h} {m}")
        evidence = {}
        for k in TAGS:
            if not any(k in features for _, clauses in marked.values() for _, features in clauses):
                continue
            try:
                evidence[k] = check.first_failure(program, marked, ice.Budget(10000), k) or "pass"
            except ice.SearchStopped:
                evidence[k] = "unknown"
        result[m] = evidence
    return h, result


def replay(gap, probes, workers):
    data = native.inputs_for(gap)
    exports = checked_exports(gap)
    tasks = [(h, data[h], exports[h], [d[h]["certificate"] for d in probes.values()
                                     if h in d and d[h].get("certificate")]) for h in sorted(gap)]
    with pinned.package(commit=run.COMMIT, source_sha256=run.SOURCE) as pkg:
        with get_context("spawn").Pool(workers, maxtasksperchild=1) as pool:
            return dict(pool.map(partial(one, package=pkg), tasks, chunksize=1))
