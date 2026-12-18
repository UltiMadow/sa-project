"""Separate frontend cost from prefix scheduling on the previous unstable cohort.

This is a timed diagnostic only. No result is merged into the 805-input scores.
"""

import argparse
import csv
import json
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

FRONT = "frontend-only"
FIELDS = ("sha256", "input", "profile", "status", "import_ms", "prefix_ms", "prefix_complete",
          "prefix_queries", "location_ms", "location_grant_ms", "pairs_ms", "pairs_grant_ms",
          "ice_ms", "probe_ms", "completion_ms", "check_ms")


def worker(package, path, method, limit):
    # Only in a fresh child. Each callback reports after its stage returns so
    # a hard timeout can preserve the completed measurements.
    from time import monotonic
    sys.path.insert(0, str(package.parent))
    from loopinv import verify, scheduling, locations, disjunctions
    from loopinv.chc import load_chc
    from loopinv.ice import Budget, SearchStopped
    if Path(verify.__file__).parent != package:
        raise RuntimeError("wrong snapshot")

    def emit(**fields):
        print(json.dumps(fields), flush=True)

    before = scheduling.Interleaver.before_pool

    def observe(self, *args, **kwargs):
        result = before(self, *args, **kwargs)
        event = self.early_event
        if event:
            emit(prefix_ms=event["elapsed_ms"], prefix_complete=int(event["completed"]),
                 prefix_queries=event["queries"])
        return result

    def watch(attempt, name):
        def wrapper(*args, **kwargs):
            result = attempt(*args, **kwargs)
            stats = result[1]
            if stats:
                emit(**{name+"_ms":stats["elapsed_ms"], name+"_grant_ms":stats.get("prefix_grant_ms",0)})
            return result
        return wrapper

    scheduling.Interleaver.before_pool = observe
    locations.attempt = watch(locations.attempt, "location")
    disjunctions.attempt = watch(disjunctions.attempt, "pairs")
    wall = Budget(limit)
    try:
        program = load_chc(path, budget=wall)
        emit(import_ms=round(1000*(monotonic()-wall.started),3))
        result = verify.solve(program.loop, method, timeout_ms=wall.remaining_ms())
        emit(ice_ms=result["ice_ms"], probe_ms=result["probe_ms"], completion_ms=result["search_ms"])
        start = monotonic()
        if result["status"] == "PROVED":
            program.check_invariant(result["invariant"], wall)
        elif result["status"] == "VIOLATED":
            program.check_trace(result["trace"], wall)
        wall.remaining_ms()
        emit(status=result["status"], check_ms=round(1000*(monotonic()-start),3))
    except SearchStopped:
        emit(status="UNKNOWN")


def schedule(ids, first, last):
    methods = (first, FRONT, last)
    for j,h in enumerate(sorted(ids)):
        offset = j % 3
        for profile in methods[offset:]+methods[:offset]:
            yield h,profile


def diagnostic(archive):
    from . import chc_prefix_budget as run, chc_prefix_budget_report as report
    from .chc_baseline import LIMIT_MS, LIMIT_AS
    cfg, info, data, _, prior, external, labels = report.load(archive)
    source = {h:b for h,b in run.chc26.load_dev() if h in prior}
    workers = cfg[run.B]["workers"]

    def job(item):
        h,profile = item
        package = pkgs[run.A if profile==run.A else run.B]
        strategy = run.B if profile==run.B else run.A
        row = dict(sha256=h,input=info[h]["input"],profile=profile)
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)/"input.smt2"
            path.write_bytes(source[h])
            cmd = ["prlimit","--core=0",f"--as={LIMIT_AS}","--",sys.executable,"-I","-B",
                   Path(__file__).resolve(),"--worker",package,path,strategy,str(LIMIT_MS)]
            try:
                raw = subprocess.run(cmd, cwd=tmp, stdout=subprocess.PIPE,
                                     timeout=LIMIT_MS/1000, check=True).stdout
            except subprocess.TimeoutExpired as exc:
                raw = exc.stdout or b""
                row["status"] = "TIMEOUT"
        for line in raw.splitlines():
            if line.endswith(b"}"):
                fields = json.loads(line)
                if "status" in row:
                    fields.pop("status",None)
                row.update(fields)
        if row.get("status") not in ("TIMEOUT","UNKNOWN","PROVED","VIOLATED"):
            raise ValueError("missing diagnostic result")
        votes = dict(external[h], probe=row, main=data[run.B][h])
        if report.old.conflicts(votes,labels[h]):
            raise ValueError("diagnostic conflict "+h)
        return row

    with run.packages() as pkgs, ThreadPoolExecutor(workers) as pool:
        if run.config(pkgs, workers) != cfg:
            raise ValueError("changed timing environment")
        return list(pool.map(job,schedule(prior,run.A,run.B)))


if __name__=="__main__":
    if sys.argv[1:2]==["--worker"]:
        worker(Path(sys.argv[2]),Path(sys.argv[3]),sys.argv[4],int(sys.argv[5]))
    else:
        from . import chc_prefix_budget as run
        parser = argparse.ArgumentParser(description=__doc__)
        parser.add_argument("--archive",type=Path,default=run.ARCHIVE)
        parser.add_argument("--output",type=Path,required=True)
        args = parser.parse_args()
        if args.output.exists():
            raise FileExistsError(args.output)
        results = diagnostic(args.archive)
        with args.output.open("x",newline="",encoding="utf-8") as f:
            writer = csv.DictWriter(f,FIELDS,lineterminator="\n")
            writer.writeheader()
            writer.writerows(results)
        print("Recorded",len(results),"stage diagnostics")
