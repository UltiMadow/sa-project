"""Recompute cache use and refinement effort from development diagnostics."""
import argparse
import json
from pathlib import Path
from statistics import median

from .chc_deep_gap_report import write_csv
from .chc_filter_cost import study
from .chc_context_probe import describe
from .chc_next import cohort


def evaluate(folder, write):
    modes = json.loads((folder/"probe_config.json").read_text())["methods"]
    study(folder, 0, modes)
    info, *_ = cohort()
    rows = []
    for batch in map(json.loads, (folder/"probes.jsonl").read_text().splitlines()):
        for r in batch:
            phase = (r["details"] or {}).get("stats", {}).get("partitions", {})
            d = describe(r, info[r["sha256"]])
            counts = {k: phase.get(k, 0) for k in ("vector_hits", "term_hits", "term_builds",
                      "skipped_sources", "batch_added", "ranked_options", "chosen_bits", "chosen_pairs")}
            rows.append(dict(sha256=r["sha256"], input=d["input"], method=r["method"],
                             halt=d["halt"], restart_ms=d["restart_ms"], finished=d["finished"],
                             rounds=d["restart_rounds"], **counts))
    write_csv(folder, "effects.csv", rows, write)
    for m in modes:
        rs = [r for r in rows if r["method"] == m]
        times = [r["restart_ms"] for r in rs if r["restart_ms"] is not None]
        print(m, "with restarts", len(times), "median_ms", median(times) if times else None,
              {k: sum(r[k] for r in rs) for k in ("finished", "rounds", *counts)})


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("folder", type=Path)
    p.add_argument("--write", action="store_true")
    a = p.parse_args()
    evaluate(a.folder, a.write)
