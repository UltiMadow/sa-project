"""Show matched wall times for the timing-sensitive cases and stage successes."""
import argparse
import json
from pathlib import Path

from .hull_trials import inputs, report, write_csv, MAIN, BASE


def analyze(root, write=False):
    methods = [MAIN, BASE, "lean-hull", "early-hull"]
    rows = []
    for group, folder in (("multi", root), ("poly", root/"poly")):
        info, _, _ = inputs(group)
        cfg = json.loads((folder/"config.json").read_text())
        if cfg["methods"] != methods or cfg["group"] != group or cfg["ids"] != sorted(info):
            raise ValueError("wrong experiment")
        _, data = report.read_rows(folder, info, cfg, sorted(info))
        for h in sorted(info):
            obs = [data[m][h] for m in methods]
            fitted = any(r["reason"].startswith("sampled polynomial") for r in obs)
            if not fitted and len({r["status"] for r in obs}) == 1:
                continue
            row = dict(sha256=h, group=group, input=info[h]["input"], sampled=int(fitted))
            for r in obs:
                m = r["method"]
                row[m] = r["status"]
                row[m+"_ms"] = r["elapsed_ms"]
                row[m+"_queries"] = r.get("queries")
            rows.append(row)
        prev, early = (data[m] for m in methods[2:])
        solved = report.solved(prev) & report.solved(early)
        print(group, "common", len(solved), "saved s",
              round(sum(prev[h]["elapsed_ms"]-early[h]["elapsed_ms"] for h in sorted(solved))/1000, 3))
        if group == "multi":
            for r in rows:
                print(Path(r["input"]).name[:20], *(r[m+"_ms"] for m in methods))
    write_csv(root, "scheduling.csv", rows, write)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("--write", action="store_true")
    args = parser.parse_args()
    analyze(args.root, args.write)
