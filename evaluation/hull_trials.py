"""Rotating matched trials with pinned sampled-hull and quadratic-chc controls."""
import argparse
import json
import os
from pathlib import Path
import platform

import z3

from . import polynomial_eval as poly
from .chc_next import BASE, SOURCE, COMMIT, cohort, select, report, stage, ROOT
from .chc_deep_gap_report import write_csv

MAIN = poly.NEW


def inputs(group):
    if group == "poly":
        from .polynomial_suite import suite
        samples = suite(ROOT.parent/"synthetic-polynomial")
        info = {h: dict(input=c.name, group=c.family, shape="multi",
                        label="unsat" if c.bug else "sat") for h, (c, _) in samples.items()}
        return info, {h: b for h, (_, b) in samples.items()}, samples
    info, *_ = cohort()
    keys = select(info, group)
    dev = dict(stage.chc26.load_dev())
    return {h: info[h] for h in keys}, {h: dev[h] for h in keys}, None


def protocol(group, methods, keys):
    sha = stage.base.sha
    return dict(group=group, methods=methods, limit_ms=10000, limit_as=stage.base.LIMIT_AS,
                ids="dev" if group == "dev" else keys,
                dev=None if group == "poly" else stage.chc26.PARTITIONS["dev"],
                runner=sha(Path(stage.__file__)), worker=sha(Path(stage.layers.__file__)),
                timer=sha(Path(stage.run.__file__)))


def measure(folder, raw, params, workers):
    cpus = sorted(os.sched_getaffinity(0))[:min(workers, len(raw))]
    methods = params["methods"]
    if workers <= 0 or not cpus:
        raise ValueError("invalid number of workers")
    folder.mkdir(parents=True, exist_ok=True)
    with (stage.pinned.package(commit=poly.HULL, source_sha256=poly.DIGEST) as main,
          stage.pinned.package(commit=COMMIT, source_sha256=SOURCE) as old,
          stage.layers.snapshot("current") as current):
        packages = {m: {BASE: old, MAIN: main}.get(m, current) for m in methods}
        cfg = dict(params, cpus=cpus, z3=z3.get_version_string(), python=platform.python_version(),
                   source={m: stage.pinned.fingerprint(pkg) for m, pkg in packages.items()})
        meta, path = folder/"config.json", folder/"runs.jsonl"
        if meta.exists():
            if json.loads(meta.read_text()) != cfg:
                raise ValueError("configuration changed")
        elif path.exists():
            raise ValueError("unidentified records")
        else:
            meta.write_text(json.dumps(cfg, indent=2)+"\n")
        done = {json.loads(s)[0]["sha256"] for s in path.read_text().splitlines()} if path.exists() else set()
        tasks = []
        for i, h in enumerate(sorted(raw)):
            j = i % len(methods)
            if h not in done:
                tasks.append((h, raw[h], methods[j:]+methods[:j], 10000))
        with path.open("a") as out:
            for i, batch in enumerate(stage.run.blocks(tasks, [[c] for c in cpus], stage.job, packages), len(done)+1):
                out.write(json.dumps(batch, separators=(",", ":"))+"\n")
                out.flush()
                if i % 100 == 0 or i == len(raw):
                    print(folder.name, i, len(raw), flush=True)


def costs(folder, info, data, samples, write):
    rows = []
    for m, d in data.items():
        for group in ("all", *sorted({r["group" if samples else "shape"] for r in info.values()})):
            keys = {h for h in info if group == "all" or info[h]["group" if samples else "shape"] == group}
            hits = report.solved(d) & keys
            old = report.solved(data[MAIN]) & keys
            common = hits & old
            row = dict(method=m, group=group, n=len(keys), proved=len(report.solved(d, report.P) & keys),
                       violated=len(report.solved(d, report.V) & keys), gain=len(hits-old), loss=len(old-hits),
                       wall_s=round(sum(d[h]["elapsed_ms"] for h in sorted(keys))/1000, 3),
                       common=len(common), saved_s=round(sum(data[MAIN][h]["elapsed_ms"]-d[h]["elapsed_ms"]
                                                        for h in sorted(common))/1000, 3))
            if samples:
                ids = {c: h for h, (c, _) in samples.items()}
                pairs = [c for c, h in ids.items() if h in keys and c.shear and not c.bug]
                row.update(plain=sum(ids[c.plain] in hits for c in pairs),
                           shear=sum(ids[c] in hits for c in pairs),
                           retained=sum(ids[c] in hits and ids[c.plain] in hits for c in pairs))
            if group == "all":
                print(*row.values())
            rows.append(row)
    write_csv(folder, "cost.csv", rows, write)


def trial(folder, group, candidates, workers=0, run=False, offset=0):
    methods = [MAIN, BASE, *candidates]
    if not candidates or len(set(methods)) != len(methods):
        raise ValueError("expected distinct methods")
    offset %= len(methods)
    methods = methods[offset:]+methods[:offset]
    info, raw, samples = inputs(group)
    keys = sorted(info)
    params = protocol(group, methods, keys)
    if run:
        measure(folder, raw, params, workers)
    cfg = json.loads((folder/"config.json").read_text())
    if (any(cfg[k] != v for k, v in params.items()) or cfg["source"][MAIN] != poly.DIGEST or
            cfg["source"][BASE] != SOURCE or set(cfg["source"]) != set(methods) or
            len({cfg["source"][m] for m in candidates}) != 1):
        raise ValueError("wrong controls or cohort")
    _, data = report.read_rows(folder, info, cfg, keys)
    if samples:
        if workers:
            poly.replay(samples, data)
        text = report.table(info, data)
        path = folder/"comparison.csv"
        if run:
            path.write_text(text)
        if path.read_text() != text:
            raise ValueError("changed observations")
    else:
        report.summarize(folder, workers=workers, write=run)
    costs(folder, info, data, samples, run)
    return data


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("folder", type=Path)
    p.add_argument("group", choices=("poly", "multi", "filters", "dev", "stress", "mixed"))
    p.add_argument("candidates", nargs="+")
    p.add_argument("--run", action="store_true")
    p.add_argument("--workers", type=int, default=0)
    p.add_argument("--offset", type=int, default=0)
    args = p.parse_args()
    trial(**vars(args))
