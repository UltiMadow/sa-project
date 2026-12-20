"""Export actual models of the historical single-core winners on the 30 overlaps."""
import argparse
import json
from pathlib import Path
import tempfile

from .mixed_budget import cohort
from .chc_next import ROOT, stage


def export(h, raw, method):
    engine = stage.run
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp)/"input.smt2"
        path.write_bytes(raw)
        cmd = engine.command(method, {engine.E5: None}, path)
        cmd.insert(-1, {"spacer": "-model", "eldarica": "-ssol"}.get(method, "--print-witness"))
        stats, text, err, code = engine.timed(cmd, tmp, 20000)
    result = dict(sha256=h, engine=method, **stats)
    output = text.decode().strip()
    if output.startswith("unsat"):
        raise ValueError("unexpected conflict")
    if code != 0 or not output.startswith("sat"):
        return dict(result, status="missing")
    if method.startswith("golem-"):
        marker = "Internal witness validation successful!"
        if not output.endswith(marker):
            return dict(result, status="unvalidated")
        output = output[:-len(marker)].strip()
    body = output[3:].strip()
    if not body.startswith("(") or not body.endswith(")"):
        return dict(result, status="unavailable")
    return dict(result, status="exported", model=body[1:-1].strip())


def export_all(folder, workers):
    import os
    _, ext = cohort()
    cfg = json.loads((ROOT/"strong/config.json").read_text())
    for path, key in ((stage.run.Z3, "z3_sha"), (stage.run.BINARY, "eld_sha"), (stage.run.GOLEM, "golem_sha")):
        if stage.base.sha(path) != cfg[key]:
            raise ValueError("wrong baseline binary")
    tasks = sorted((h, m) for h, methods in ext.items() for m in methods)
    dev = dict(stage.chc26.load_dev())
    cpus = [[c] for c in sorted(os.sched_getaffinity(0))[:workers]]
    args = [(h, dev[h]) for h in sorted(ext) if ext[h]]
    with (folder/"models.jsonl").open("x") as out:
        for batch in stage.run.blocks(args, cpus, export_group, ext):
            for item in batch:
                out.write(json.dumps(item, separators=(",", ":"))+"\n")
            out.flush()
    print(len(tasks), "historical wins across", len(args), "programs")


def export_group(h, raw, ext):
    return [export(h, raw, m) for m in ext[h]]


def retry(folder):
    """Retry only missing exports, retaining all first attempts."""
    _, ext = cohort()
    dev = dict(stage.chc26.load_dev())
    with (folder/"retry.jsonl").open("x") as out:
        for r in map(json.loads, (folder/"models.jsonl").read_text().splitlines()):
            if r["status"] != "exported":
                h, m = r["sha256"], r["engine"]
                if m not in ext[h]:
                    raise ValueError("unexpected input")
                result = export(h, dev[h], m)
                out.write(json.dumps(result, separators=(",", ":"))+"\n")
                print(h[:8], m, result["status"])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("--workers", type=int, default=10)
    parser.add_argument("--retry", action="store_true")
    args = parser.parse_args()
    if args.retry:
        retry(args.folder)
    else:
        export_all(args.folder, args.workers)
