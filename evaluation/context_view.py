"""Build an offline, filterable view of the audited paired CSVs."""
import argparse
import csv
import json
from pathlib import Path

from .context_trials import METHODS


def load(folder):
    def rows(name):
        with (folder/name).open() as f:
            return list(csv.DictReader(f))
    repeats = {(r["sha256"],r["method"]):r["sequence"].split() for r in rows("retest.csv")}
    items = []
    for r in rows("comparison.csv"):
        name = Path(r["input"]).name.removesuffix("_000.smt2")
        values = [[r[m],float(r[m+"_elapsed_ms"]),r[m+"_reason"],repeats.get((r["sha256"],m))]
                  for m in METHODS]
        items.append(dict(name=name,path=r["input"],shape=r["shape"],values=values))
    if len(items)!=805:
        raise ValueError("incomplete comparison")
    return dict(methods=METHODS,items=items)


def render(folder,write):
    data = json.dumps(load(folder),ensure_ascii=False,separators=(",",":")).replace("<","\\u003c")
    text = Path(__file__).with_suffix(".html").read_text().replace("__EXPERIMENT_DATA__",data)
    page = folder/"comparison.html"
    if write:
        page.write_text(text)
    elif page.read_text()!=text:
        raise ValueError("offline view is stale")


if __name__=="__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("folder",type=Path)
    p.add_argument("--write",action="store_true")
    args = p.parse_args()
    render(args.folder,args.write)
