"""Supplementary stage costs and settled extra time on the previous unstable cohort."""

import json
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path


def worker(package, path, method, limit):
    # Reuse B's measurement callbacks in an isolated child. Only C has an
    # account. A partial last line after a hard kill never earns a decision.
    sys.path.insert(0,str(Path(__file__).resolve().parent))
    from chc_prefix_stages import worker as observe
    if method == "shared-budget":
        sys.path.insert(0,str(package.parent))
        from loopinv import shared_budget
        if Path(shared_budget.__file__).parent != package:
            raise ValueError("wrong measurement snapshot")

        def emit(pool):
            print(json.dumps(pool.report(),separators=(",",":")),flush=True)

        class Measured(shared_budget.SharedBudget):
            def __init__(self,wall):
                super().__init__(wall)
                emit(self)

            def finish(self,phase,elapsed_extra):
                super().finish(phase,elapsed_extra)
                emit(self)

        shared_budget.SharedBudget = Measured
    observe(package,path,method,limit)


if __name__=="__main__":
    if sys.argv[1:2]!=["--worker"]:
        raise SystemExit("use evaluation.chc_shared_budget_report")
    worker(Path(sys.argv[2]),Path(sys.argv[3]),sys.argv[4],int(sys.argv[5]))
    raise SystemExit(0)


from . import chc_shared_budget as run
from .chc_prefix_stages import FIELDS as STAGE_FIELDS

PHASES = ("bmc","retry","location","context")
FIELDS = (*STAGE_FIELDS,"limit_ms","remaining_ms",
          *(p+"_"+k for p in PHASES for k in ("granted_ms","spent_ms")))


def fields_for(event):
    if "limit_ms" in event:
        for kind in ("granted_ms","spent_ms"):
            values = event.pop(kind)
            if set(values)-set(PHASES):
                raise ValueError("unrecognized extra time")
            for phase in PHASES:
                event[phase+"_"+kind] = values.get(phase,0)
    return event


def schedule(ids):
    for h,_,profile in run.schedule((h,None) for h in sorted(ids)):
        yield h,profile


def diagnostic(inputs,ids):
    from . import chc_report as old
    from .chc_baseline import LIMIT_MS, LIMIT_AS
    cfg, info, data, _, _, external, labels = inputs
    source = {h:b for h,b in run.chc26.load_dev() if h in ids}
    workers = cfg[run.B]["workers"]

    def job(item):
        h,profile = item
        package = pkgs[profile]
        strategy = run.STRATEGY[profile]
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
                fields = fields_for(json.loads(line))
                if "status" in row:
                    fields.pop("status",None)
                row.update(fields)
        if row.get("status") not in ("TIMEOUT","UNKNOWN","PROVED","VIOLATED"):
            raise ValueError("missing diagnostic result")
        votes = dict(external[h], probe=row, main=data[run.A][h])
        if old.conflicts(votes,labels[h]):
            raise ValueError("diagnostic conflict "+h)
        return row

    with run.packages() as pkgs, ThreadPoolExecutor(workers) as pool:
        if run.config(pkgs, workers) != cfg:
            raise ValueError("changed timing environment")
        return list(pool.map(job,schedule(ids)))
