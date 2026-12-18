"""Single diagnostic pass on every A timeout. Baseline outcomes do not enter selection."""

import argparse
import csv
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path

from . import chc_search_traces as run, chc26, pinned, chc_baseline as base


def unresolved():
    with (run.PRIOR/"comparison.csv").open() as f:
        rows = list(csv.DictReader(f))
    ids = {r["sha256"] for r in rows if r[run.A] == "TIMEOUT"}
    if len(rows) != 805 or len(ids) != 131:
        raise ValueError("wrong A timeouts")
    return ids


def summarize(row):
    # Retain stage exits and budgets. Only the matched runs need per-round witnesses.
    for event in row["events"]:
        for name in ("steps", "history", "levels", "edges"):
            if name in event:
                event[name+"_count"] = len(event.pop(name))
    return row


def scan(root):
    settings = json.loads((root/"settings.json").read_text())
    if (settings["commit"] != run.A_COMMIT or settings["probe"] != base.sha(run.PROBE)
            or settings["runner"] != base.sha(Path(run.__file__))
            or settings["comparison"] != base.sha(run.PRIOR/"comparison.csv")):
        raise ValueError("diagnostic setup changed")
    ids = unresolved()
    dev = dict(chc26.load_dev())
    items = [(h, dev[h]) for h in sorted(ids)]
    with (pinned.package(commit=run.A_COMMIT, source_sha256=run.A_SOURCE) as pkg,
          ThreadPoolExecutor(settings["slots"]) as pool, (root/"frontier.jsonl").open("x") as f):
        def one(item):
            return summarize(run.probe(item, pkg, 0))

        for i, row in enumerate(pool.map(one, items), 1):
            print(json.dumps(row, separators=(",", ":")), file=f, flush=True)
            if i % 20 == 0 or i == len(items):
                print(i, flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=run.OUT)
    scan(parser.parse_args().output)
