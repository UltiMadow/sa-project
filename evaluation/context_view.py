"""Build an offline, filterable view of the audited paired CSVs."""
import argparse
import csv
import json
from pathlib import Path

from .context_trials import METHODS


def load(folder,methods=METHODS):
    def rows(name):
        with (folder/name).open() as f:
            return list(csv.DictReader(f))
    repeats = {(r["sha256"],r["method"]):r["sequence"].split() for r in rows("retest.csv")}
    items = []
    for r in rows("comparison.csv"):
        name = Path(r["input"]).name.removesuffix("_000.smt2")
        values = [[r[m],float(r[m+"_elapsed_ms"]),r[m+"_reason"],repeats.get((r["sha256"],m))]
                  for m in methods]
        items.append(dict(name=name,path=r["input"],shape=r["shape"],values=values))
    if len(items)!=805:
        raise ValueError("incomplete comparison")
    return dict(methods=methods,items=items)


def render(folder,write,methods=METHODS,*,title="布尔混合精化实验",
           labels=("对照","M14.1","M14.2","M14.3","M14.4")):
    if len(labels)!=len(methods):
        raise ValueError("method labels mismatch")
    data = json.dumps(load(folder,methods),ensure_ascii=False,separators=(",",":")).replace("<","\\u003c")
    template = Path(__file__).with_suffix(".html").read_text()
    names = json.dumps(labels,ensure_ascii=False,separators=(",",":"))
    text = (template.replace("__TITLE__",title).replace("__COMPARATOR__",methods[0])
            .replace("__LABELS__",names).replace("__EXPERIMENT_DATA__",data))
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
