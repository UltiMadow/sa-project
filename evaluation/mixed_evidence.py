"""Replay solver certificates, abstract-path bridges and external signature tests."""
import argparse
import os
from pathlib import Path
import sys

import z3

from . import hull_release as release
from .chc_deep_gap_report import write_csv
from .chc_next import stage
from .mixed_budget import cohort
from .mixed_signatures import check


def equivalent(bank, args, clauses, bits, budget):
    """Does the exact external formula factor through this Boolean signature?"""
    from loopinv.synthesis import state_values
    loop = bank.loop
    x, y = loop.state, loop.next_state
    solver = z3.Solver()
    for i in loop.bool_slots:
        solver.add(z3.Or(x[i] == 0, x[i] == 1), z3.Or(y[i] == 0, y[i] == 1))
    solver.add(*(x[i] == y[i] for i in bits))
    body = z3.And(*(a for a, _ in clauses))

    def apply(frame):
        return z3.substitute(body, *((v, t != 0 if z3.is_bool(v) else t)
                                    for v, t in zip(args, frame, strict=True)))

    solver.add(apply(x) != apply(y))
    # Lazy separation. UNSAT even with a subset of equalities suffices;
    # a countermodel must satisfy ALL atom equalities before acceptance.
    while budget.check(solver, "verification") == z3.sat:
        model = solver.model()
        a, b = (bank.vector(state_values(model, frame)) for frame in (x, y))
        if a == b:
            return "different"
        for i, (u, v) in enumerate(zip(a, b, strict=True)):
            if u != v:
                t = bank.cuts[min(u, v)]
                solver.add((bank.exprs[0][i] <= t) == (bank.exprs[1][i] <= t))
    return "fits"


def judge(p, record, bits, bank):
    from .chc_native_check import terms, first_failure
    from loopinv import ice
    result = dict(sha256=record["sha256"], engine=record["engine"], check=record["status"],
                  projected="", full="")
    if record["status"] != "exported":
        return result
    try:
        model = terms(p, record["model"])
        if first_failure(p, model, ice.Budget(7500)):
            raise ValueError("invalid external model")
        (args, cs), = model.values()
        # The shape of z3.simplify's top-level conjunction depends on AST
        # construction order. Keep only semantic decisions in this audit.
        result["check"] = "valid"
        full = tuple(p.loop.bool_slots)
        result["full"] = equivalent(bank, args, cs, full, ice.Budget(15000))
        if result["full"] == "different" or set(bits) == set(full):
            result["projected"] = result["full"]
        else:
            result["projected"] = equivalent(bank, args, cs, bits, ice.Budget(15000))
    except ice.SearchStopped:
        if result["check"] != "valid":
            result["check"] = "timeout"
        else:
            result["projected"] = "timeout"
            if not result["full"]:
                result["full"] = "timeout"
    return result


def work(h, raw, cases, budgets, links, exported, ladder, repeats, pkg):
    sys.path.insert(0, str(pkg.parent))
    from loopinv import chc, ice
    from loopinv.zone_refinement import Partitioned
    if Path(chc.__file__).parent != pkg:
        raise ValueError("wrong checker")
    p = chc.parse_chc(raw.decode(), timeout_ms=30000)
    bank = Partitioned(p.loop, p.loop.bool_slots, {})
    bits = tuple(cases[0]["bits"])
    if any(i not in p.loop.bool_slots for i in bits):
        raise ValueError("not a control bit")
    proofs = 0
    for r in repeats:
        if r["status"] == "PROVED":
            p.check_invariant(r["certificate"], ice.Budget(15000))
            proofs += 1
    for r in budgets:
        if r["status"] == "PROVED":
            p.check_invariant(r["events"][-1]["proof"], ice.Budget(15000))
            proofs += 1
    for case in cases:
        if case["stop"] == "proved":
            p.check_invariant(case["proof"], ice.Budget(15000))
            proofs += 1
    verified = []
    for label in ("full", "projection"):
        if label not in links:
            continue
        r = links[label]
        if r["stop"] == "obstruction":
            if len(r["path"]) != 2*(r["depth"]+1):
                raise ValueError("incorrect obstruction length")
            k = p.loop.bool_slots if label == "full" else bits
            if check(p.loop, bank, k, r["path"]) != r["bridges"]:
                raise ValueError("incorrect bridge count")
            verified.append(label)
    ints = [i for i in range(len(p.loop.state)) if i not in p.loop.bool_slots]
    if ladder is None:
        ladder = dict(ints=ints, controls=list(p.loop.bool_slots), cuts=bank.cuts, models=[])
    if (ladder["ints"] != ints or ladder["controls"] != list(p.loop.bool_slots)
            or ladder["cuts"] != bank.cuts):
        raise ValueError("unexpected numeric axes")
    strict = ladder.get("strict", {})
    if strict.get("stop") == "obstruction":
        slots = tuple(p.loop.bool_slots)+tuple(ints[:10])
        if (len(strict["path"]) != 2*(strict["depth"]+1) or
                check(p.loop, bank, slots, strict["path"]) != strict["bridges"] or
                any(m["active"] == "fits" for m in ladder["models"])):
            raise ValueError("inconsistent projection evidence")
    from .mixed_ladder import expand
    from .mixed_domain import enrich
    from .chc_native_check import terms
    extensions = {m["engine"]:m for m in ladder["models"]}
    for record in exported:
        selected = extensions.get(record["engine"], {})
        for field in ("thresholds", "axes", "both"):
            if selected.get(field) != "fits":
                continue
            if field == "both" and "fits" in (selected["thresholds"], selected["axes"]):
                continue
            basis = Partitioned(p.loop, p.loop.bool_slots, {})
            if field in ("axes","both"):
                expand(basis, ints)
            if field in ("thresholds","both"):
                enrich(basis, p.loop.constants)
                if basis.cuts != ladder["dense_cuts"]:
                    raise ValueError("incorrect enrichment")
            (args, clauses), = terms(p, record["model"]).values()
            if equivalent(basis, args, clauses, p.loop.bool_slots, ice.Budget(15000)) != "fits":
                raise ValueError("inconsistent expressibility result")
    models = [judge(p, r, bits, bank) for r in exported]
    keys = ['full' if x=='full' else 'projected' for x in verified]
    if any(r[k] == 'fits' for r in models for k in keys):
        raise ValueError("model and path contradict each other")
    if "full" in verified and any(r["mode"] in ("fixed", "split", "all_bits") and
                                  r["stop"] == "proved" for r in cases):
        raise ValueError("contradictory signature evidence")
    return dict(sha256=h, proofs=proofs, paths=len(verified), strict=int(strict.get("stop")=="obstruction"), models=models)


def run(folder, workers, write, initial=False):
    from collections import Counter, defaultdict
    info, ext = cohort()
    dev = dict(stage.chc26.load_dev())

    def rows(name):
        from .mixed_records import records
        return records(folder, name)

    def index(name, key):
        rs = rows(name)
        if sorted(map(key, rs)) != list(info):
            raise ValueError("unexpected cohort")
        return {key(r): r for r in rs}

    budgets = index("budget", lambda b: b[0]["sha256"])
    from .mixed_records import extended
    if initial:
        domains = index("domain", lambda r:r["sha256"])
        links = index("bridges", lambda r:r["sha256"])
        ladder = dict.fromkeys(info, None)
    else:
        domains, links = extended(folder, info, ext)
        ladder = index("ladder", lambda r:r["sha256"])
    repeats = defaultdict(list)
    for r in ([] if initial else rows("repeat")):
        repeats[r["sha256"]].append(r)
    selected = {h for h in info if not initial and any(c["stop"] == "proved" and c.get("followup") not in ("limits", "extended")
                                      for c in domains[h]["stages"])}
    if set(repeats) != selected or any(sorted(r["repeat"] for r in group) != [0,1,2]
                                       for group in repeats.values()):
        raise ValueError("wrong retest cohort")
    models = defaultdict(list)
    first = rows("models")
    retry = {(r["sha256"], r["engine"]): r for r in rows("retry")}
    if set(retry) != {(r["sha256"], r["engine"]) for r in first if r["status"] != "exported"}:
        raise ValueError("inconsistent retries")
    for r in first:
        models[r["sha256"]].append(retry.get((r["sha256"], r["engine"]), r))
    if sorted((h, r["engine"]) for h in models for r in models[h]) != sorted(
            (h, m) for h, methods in ext.items() for m in methods):
        raise ValueError("incomplete external export")
    tasks = [(h, dev[h], domains[h]["stages"], budgets[h], links[h], models[h], ladder[h], repeats[h]) for h in info]
    cpus = [[c] for c in sorted(os.sched_getaffinity(0))[:workers]]
    with stage.pinned.package(commit=release.RELEASE, source_sha256=release.SOURCE_SHA) as pkg:
        evidence = list(stage.run.blocks(tasks, cpus, work, pkg))
    checks = [row for r in sorted(evidence, key=lambda r: r["sha256"]) for row in r.pop("models")]
    write_csv(folder, "model_checks.csv", checks, write)
    if not initial:
        write_csv(folder, "evidence.csv", sorted(evidence, key=lambda r: r["sha256"]), write)
    print("checked", sum(r["proofs"] for r in evidence), "proofs and", sum(r["paths"] for r in evidence), "paths +", sum(r["strict"] for r in evidence), "strict")
    print(Counter((r["check"], r["full"], r["projected"]) for r in checks))
    print("programs", len({r["sha256"] for r in checks if r["check"] == "valid"}))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("--workers", type=int, default=10)
    parser.add_argument("--write", action="store_true")
    parser.add_argument("--initial", action="store_true", help="check model eligibility before the ladder")
    args = parser.parse_args()
    run(args.folder, args.workers, args.write, args.initial)
