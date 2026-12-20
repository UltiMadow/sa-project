"""Relate the matched 805-pair run to the previous archive and external results."""
import argparse
import csv
from pathlib import Path

from .chc_deep_gap_report import DEEP, ENGINES, comparison, write_csv
from .chc_next import BASE, SOURCE, ROOT, report, cohort, run_batch
from .chc_quadratic import reference_table
from .polynomial_eval import NEW, DIGEST


def light_study(folder, info, cfg, data, write, replay):
    # All primary changes plus successful adaptive stage probes. Include a
    # timeout shared by both arms if the isolated stage can actually prove it.
    with (ROOT/"sampled-hull/features.csv").open() as f:
        subjects = {r["sha256"] for r in csv.DictReader(f)
                    if r["mode"] == "adaptive" and r["status"] == "proved"}
    ids = sorted(subjects | {h for h in info if data[BASE][h]["status"] != data[NEW][h]["status"]})
    if not set(ids) <= info.keys():
        raise ValueError("not a development sample")
    rows = []
    for i in range(3):
        methods = [NEW, BASE] if i % 2 == 0 else [BASE, NEW]
        out = folder/("light"+str(i+1))
        if write:
            run_batch(out, methods, ids, 6)
        meta, run = report.read(out, info)
        if (meta["methods"] != methods or meta["ids"] != ids or len(meta["cpus"]) > 6 or
                any(meta[k] != cfg[k] for k in ("limit_ms", "source", "z3", "python", "driver"))):
            raise ValueError("wrong light run")
        if replay:
            report.replay(run, 6)
        for h in ids:
            for m in (BASE, NEW):
                r = run[m][h]
                rows.append(dict(sha256=h, input=info[h]["input"], trial=i+1, method=m,
                                 status=r["status"], ms=r["elapsed_ms"], reason=r["reason"]))
    write_csv(folder, "light.csv", rows, write)


def evaluate(folder, write=False, light=False):
    info, *_ = cohort()
    cfg, data = report.read(folder, info)
    old, archive = report.read(ROOT/"quadratic", info)
    if (cfg["ids"] != "dev" or cfg["limit_ms"] != 10000 or
            cfg["source"] != {BASE: SOURCE, NEW: DIGEST} or old["source"][BASE] != SOURCE):
        raise ValueError("unexpected solver pair")
    safe = {h for h, r in info.items() if r["label"] in ("sat", "sat_validated")}
    missing = safe - report.solved(data[NEW], report.P)
    rows = []
    for h in sorted(info):
        before, now = data[BASE][h], data[NEW][h]
        hist = archive[BASE][h]["status"]
        if len({hist, before["status"], now["status"]}) == 1 and h not in missing:
            continue
        external = [m for m in ENGINES if info[h][m] == report.P]
        rows.append(dict(sha256=h, input=info[h]["input"], shape=info[h]["shape"],
                         historical=hist, baseline=before["status"], candidate=now["status"],
                         ms=now["elapsed_ms"], reason=now["reason"], residual=int(h in missing),
                         external_proofs=len(external), external=" ".join(external)))
    paired = {f"{BASE}-historical": archive[BASE], **data}
    ref = list(reference_table(info, paired))
    external = []
    for r in comparison(info, {DEEP: data[NEW]}, missing):
        r["only_candidate"] = r.pop("only_deep")
        external.append(r)
    write_csv(folder, "reference.csv", ref, write)
    write_csv(folder, "external.csv", external, write)
    write_csv(folder, "changes.csv", rows, write)
    for r in ref:
        print(r["method"], r["proved"], r["violated"], r["group_rate"])
    print(len(missing), "remaining safe inputs")
    if light:
        light_study(folder, info, cfg, data, write, replay=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("--write", action="store_true")
    parser.add_argument("--light", action="store_true")
    args = parser.parse_args()
    evaluate(args.folder, args.write, args.light)
