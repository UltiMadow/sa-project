"""Independent second pass of the unchanged reserved-or on all 805 dev inputs."""

from __future__ import annotations

import argparse
import csv
import json
from concurrent.futures import ThreadPoolExecutor
from functools import partial
from pathlib import Path

from .chc_reserve import ARCHIVE, E, METHODS, OUT, base, bench, chc26, completed, config


def settings(original):
    return dict(original, order="ascending-sha256", runner_sha256=base.sha(Path(__file__)))


def repeat(root, parent, resume=False):
    original = json.loads((parent/"settings.json").read_text())[E]
    workers = original["workers"]
    inputs = sorted(chc26.load_dev())
    if len(inputs) != 805 or len({h for h,_ in inputs}) != len(inputs):
        raise ValueError("wrong split")
    root.mkdir(parents=True,exist_ok=True)
    info, out = root/"settings.json", root/"runs.csv"
    with bench.snapshot(E) as pkg:
        if config(dict.fromkeys(METHODS,pkg),workers)[E] != original:
            raise ValueError("cannot repeat a different solver or environment")
        cfg = settings(original)
        done = 0
        if resume and info.exists():
            if json.loads(info.read_text()) != cfg:
                raise ValueError("different repeat settings")
            if out.exists() and out.stat().st_size:
                done = completed(out,[(h,raw,E) for h,raw in inputs])
        elif info.exists() or out.exists():
            raise FileExistsError("choose a fresh directory or use --resume")
        else:
            info.write_text(json.dumps(cfg,indent=2)+"\n")
        job = partial(bench.evaluate,method=E,package=pkg)
        with out.open("a",newline="") as f, ThreadPoolExecutor(workers) as pool:
            writer = csv.DictWriter(f,bench.FIELDS,lineterminator="\n")
            if not f.tell():
                writer.writeheader()
            for i,row in enumerate(pool.map(job,inputs[done:]),done+1):
                writer.writerow(row)
                f.flush()
                if i%100 == 0 or i == len(inputs):
                    print(f"Independent repeat {i}/{len(inputs)}",flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output",type=Path,default=OUT/"repeat")
    parser.add_argument("--parent",type=Path,default=ARCHIVE)
    parser.add_argument("--resume",action="store_true")
    args = parser.parse_args()
    repeat(args.output,args.parent,args.resume)
