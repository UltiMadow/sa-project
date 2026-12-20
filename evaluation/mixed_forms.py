"""Structural upper bounds from validated models, never necessary template sizes."""
from collections import Counter, defaultdict
import argparse
import json
import math
import os
from pathlib import Path
import sys

import z3

from . import hull_release as release
from .chc_next import stage
from .chc_deep_gap_report import write_csv
from .mixed_budget import cohort


def coefficients(t, slots):
    """Normalize the linear part of a comparison, ignoring its threshold."""
    weights = Counter()
    term = z3.simplify(t, som=True)
    for arg in term.children() if z3.is_add(term) else [term]:
        if z3.is_int_value(arg):
            continue
        factor = 1
        if z3.is_mul(arg) and arg.num_args()==2 and z3.is_int_value(arg.arg(0)):
            factor, arg = arg.arg(0).as_long(), arg.arg(1)
        if arg.get_id() not in slots:
            return None
        weights[slots[arg.get_id()]] += factor
    common = math.gcd(*weights.values()) or 1
    return tuple(sorted((i, w//common) for i, w in weights.items() if w))


def profile(args, clauses):
    from loopinv.relational import nodes
    slots = {v.get_id(): i for i, v in enumerate(args) if z3.is_int(v)}
    directions, unparsed = set(), 0
    for t in nodes([a for a, _ in clauses]):
        if z3.is_quantifier(t) or not z3.is_app(t):
            unparsed += 1
            continue
        if not z3.is_bool(t) or not any(z3.is_int(a) for a in t.children()):
            continue
        if (t.num_args()!=2 or not all(z3.is_int(a) for a in t.children()) or
                t.decl().kind() not in (z3.Z3_OP_EQ, z3.Z3_OP_GE, z3.Z3_OP_GT, z3.Z3_OP_LE,
                                       z3.Z3_OP_LT, z3.Z3_OP_DISTINCT)):
            unparsed += 1
            continue
        form = coefficients(t.arg(0)-t.arg(1), slots)
        if form is None:
            unparsed += 1
        elif form:
            directions.add(form if form[0][1]>0 else tuple((i,-w) for i,w in form))
    def kind(form):
        if len(form)==1 or (len(form)==2 and tuple(w for i,w in form)==(1,-1)):
            return 0
        if len(form)==2 and form[1][1]==1 and form[0][1]==1:
            return 1
        return len(form)
    largest = max(directions, key=lambda f:(kind(f), max(abs(w) for i,w in f), f), default=())
    return dict(unparsed=unparsed, axes=len(directions), width=max(map(len,directions), default=0),
                max_coeff=max((abs(w) for f in directions for i,w in f), default=0),
                kind=kind(largest) if largest else 0,
                example="".join(f"{w:+d}*x{i}" for i,w in largest).lstrip("+"))


def work(h, raw, models, pkg):
    sys.path.insert(0, str(pkg.parent))
    from loopinv import chc
    from .chc_native_check import terms
    if Path(chc.__file__).parent != pkg:
        raise ValueError("wrong model parser")
    p = chc.parse_chc(raw.decode(), timeout_ms=30000)
    rows = []
    for m in models:
        (args, cs), = terms(p, m["model"]).values()
        rows.append(dict(sha256=h, engine=m["engine"], **profile(args, cs)))
    return rows


def run(folder, workers, write):
    import csv
    from .mixed_records import records
    info, ext = cohort()
    dev = dict(stage.chc26.load_dev())
    models = defaultdict(list)
    for name in ("models", "retry"):
        for m in records(folder, name):
            if m["status"] == "exported":
                models[m["sha256"]].append(m)
    with (folder/"model_checks.csv").open() as f:
        valid = [(r["sha256"], r["engine"]) for r in csv.DictReader(f) if r["check"]=="valid"]
    if (sorted(valid) != sorted((h,m) for h in info for m in ext[h]) or
            sorted(valid) != sorted((h,m["engine"]) for h in models for m in models[h])):
        raise ValueError("wrong model set")
    tasks = [(h, dev[h], models[h]) for h in info if ext[h]]
    cpus = [[c] for c in sorted(os.sched_getaffinity(0))[:workers]]
    if not cpus or workers < 1:
        raise ValueError("invalid worker count")
    with stage.pinned.package(commit=release.RELEASE, source_sha256=release.SOURCE_SHA) as pkg:
        batches = stage.run.blocks(tasks, cpus, work, pkg)
        rows = sorted((r for batch in batches for r in batch), key=lambda r:(r["sha256"], r["engine"]))
    write_csv(folder, "forms.csv", rows, write)
    print(len(rows), "models", Counter(r["kind"] if not r["unparsed"] else "other" for r in rows))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("--workers", type=int, default=10)
    parser.add_argument("--write", action="store_true")
    args = parser.parse_args()
    run(args.folder, args.workers, args.write)
