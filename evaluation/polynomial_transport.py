"""Diagnostic only. Transport identical source samples through a known change of frame."""
import json
from pathlib import Path
import sys


def child(package):
    sys.path.insert(0, str(package.parent))
    from unittest.mock import patch
    from loopinv import chc, locations, ice, sample_hull
    plain, changed, h = json.load(sys.stdin)
    p = chc.parse_chc(changed)
    src = locations.Graph(chc.parse_chc(plain).loop)
    dst = locations.Graph(p.loop)
    src.compress(ice.Budget(3000))
    dst.compress(ice.Budget(3000))
    if dst.live != src.live or dst.live != {0: 5, 1: 5} or not h:
        raise ValueError("unexpected input")
    sample = sample_hull.samples

    def transported(graph, budget):
        # Charge sampling and mapping to the same 1.5 s stage budget.
        # Keep the original sign axes fixed, with the original counter intact.
        points, axes = sample(src, budget)
        if graph is not dst or any(ax != (2,) for ax in axes.values()):
            raise ValueError("expected one changing counter per location")
        points[0] = {(n, m, i, a+h*i, b) for n, m, i, a, b in points[0]}
        points[1] = {(n, m, i, a, b+h*i) for n, m, i, a, b in points[1]}
        return points, axes

    stats = dict(queries=0)
    with patch.object(sample_hull, "samples", transported):
        result = sample_hull.attempt(dst, ice.Budget(3000), stats)
    if result:
        p.check_invariant(result[1])
    print(json.dumps(dict(stats=stats, proof=result[1] if result else None)))


def study(folder, run):
    import csv
    import subprocess
    from . import polynomial_eval as bench
    from .polynomial_suite import suite
    from .chc_deep_gap_report import write_csv
    from loopinv.chc import parse_chc

    inputs = suite(folder)
    with (folder/"templates.csv").open() as f:
        adaptive = {r["name"]: r for r in csv.DictReader(f) if r["mode"] == "adaptive"}
    selected = [(h, c, raw) for h, (c, raw) in inputs.items() if not c.bug and c.shear]
    path = folder/"transport.jsonl"
    if run:
        with (bench.stage.pinned.package(commit=bench.HULL, source_sha256=bench.DIGEST) as pkg,
              path.open("x") as out):
            for h, c, raw in selected:
                job = json.dumps([c.plain.render().decode(), raw.decode(), c.shear]).encode()
                cmd = [sys.executable, "-I", "-B", __file__, "--child", pkg]
                row = json.loads(subprocess.check_output(cmd, input=job, timeout=15))
                out.write(json.dumps(dict(sha256=h, **row), separators=(",", ":"))+"\n")
    rows = []
    for line, (h, c, raw) in zip(path.read_text().splitlines(), selected, strict=True):
        row = json.loads(line)
        s = row["stats"]
        if h != row["sha256"] or bool(row["proof"]) != (s["sample_stop"] == "proved"):
            raise ValueError("incorrect sample record")
        if row["proof"]:
            parse_chc(raw.decode()).check_invariant(row["proof"])
        prior = adaptive[c.name]
        rows.append(dict(name=c.name, direct=prior["status"], direct_points=prior["points"],
                         transported=s["sample_stop"], mapped_points=s["sample_points"],
                         repairs=s["sample_repairs"], ms=s["sample_ms"]))
        print(c.name, prior["points"], s["sample_points"], s["sample_stop"])
    write_csv(folder, "transport.csv", rows, run)


if __name__ == "__main__":
    if sys.argv[1:2] == ["--child"]:
        child(Path(sys.argv[2]))
    else:
        import argparse
        parser = argparse.ArgumentParser(description=__doc__)
        parser.add_argument("folder", type=Path)
        parser.add_argument("--run", action="store_true")
        args = parser.parse_args()
        study(args.folder, args.run)
