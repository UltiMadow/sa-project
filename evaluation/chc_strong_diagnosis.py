"""Development-only E5 diagnosis. The target cohort is fixed before any new run."""

import argparse
import csv
import json
import os
from pathlib import Path
import sys
import tempfile

from . import chc_strong as run
from .chc_strong import E5, PORT, base, old

CHILD = Path(__file__).with_name("chc_strong_trace.py")
PROFILES = ("profile", "repeat", "time")
DEEP = ("depth", "bmc", "spacer", "golem-split-tpa", PORT)
LONG_MS = 120_000


def cohort():
    table = old.ARCHIVE / "comparison.csv"
    manifest = dict(line.split()[::-1] for line in (table.parent/"SHA256SUMS").read_text().splitlines())
    if base.sha(table) != manifest[table.name]:
        raise ValueError("E5 reference comparison changed")
    with table.open() as f:
        data = {r["sha256"]: r for r in csv.DictReader(f)}
    misses = {h for h, r in data.items() if r[E5] == "TIMEOUT"}
    proofs = {h for h in misses if data[h]["label"] in ("sat", "sat_validated")}
    errors = {h for h in misses if data[h]["label"] == "unsat"}
    if (len(data), len(misses), len(proofs), len(errors)) != (805, 119, 105, 2):
        raise ValueError("wrong E5 cohort")
    return data, proofs, errors


def config(meta):
    return dict(source=run.SOURCE, limit=base.LIMIT_MS, long_ms=LONG_MS, profiles=list(PROFILES),
                deep=list(DEEP), cpus=meta["cpus"], previous=base.sha(old.ARCHIVE/"comparison.csv"),
                hooks={n:base.sha(CHILD.with_name(n)) for n in
                       (CHILD.name, "chc_strong_diagnosis.py", "chc_reserve_gap.py", "chc_stable_gap.py")})


def child(h, raw, mode, limit, packages):
    with tempfile.TemporaryDirectory(prefix="chc-diagnosis-") as tmp:
        path = Path(tmp)/"input.smt2"
        path.write_bytes(raw)
        if mode in run.METHODS:
            cmd = run.command(mode, packages, path)
        else:
            cmd = ["prlimit", "--core=0", f"--as={base.LIMIT_AS}", "--",
                   sys.executable, "-I", "-B", CHILD, packages[E5], path, str(limit), mode]
        stats, out, err, code = run.timed(cmd, tmp, limit)
        if mode in run.METHODS:
            native = run.parse(mode, out, err, code, tmp)
            events = [dict(event="end", **native)]
        else:
            events = [json.loads(line) for line in out.split(b"\n")[:-1] if line]
            if code:
                raise ValueError((h, mode, code, err.decode(errors="replace")[-1000:]))
        status = "TIMEOUT" if code is None else events[-1]["status"]
        return dict(sha256=h, mode=mode, limit_ms=limit, cpus=sorted(os.sched_getaffinity(0)),
                    status=status, events=events, **stats)


def job(h, raw, modes, packages):
    return [child(h, raw, mode, LONG_MS if mode in DEEP else base.LIMIT_MS, packages)
            for mode in modes]


def schedule(cpus, inputs, proofs, errors):
    single = [[c] for c in cpus]
    profiles = []
    for i,h in enumerate(sorted(proofs)):
        j = i % len(PROFILES)
        profiles.append((h, inputs[h], PROFILES[j:]+PROFILES[:j]))
    profiles += [(h, inputs[h], ("error",)) for h in sorted(errors)]
    yield "profile", single, profiles
    for name, modes, k in (("depth", DEEP[:-1], 1), ("team", (PORT,), 4)):
        groups = [cpus[i:i+k] for i in range(0, len(cpus)-k+1, k)]
        yield name, groups, [(h, inputs[h], (m,)) for h in sorted(errors) for m in modes]



def retry_command(method, path, gib):
    if method not in run.SINGLE or not (method in ("spacer", run.ELD) or method.startswith("golem-")):
        raise ValueError("expected single-core native baseline")
    if gib not in (1,2):
        raise ValueError("invalid retry limit")
    cmd = run.command(method, {E5: None}, path)
    if gib == 2:
        for a,b in ((f"--as={base.LIMIT_AS}",f"--as={base.LIMIT_AS*2}"),
                    ("-XX:ReservedAddressSpaceSize=800m","-XX:ReservedAddressSpaceSize=1600m"),
                    ("-Xmx704m","-Xmx1408m")):
            if a in cmd:
                cmd[cmd.index(a)] = b
    return cmd


def retry(h, raw, method, limits, packages):
    rows = []
    with tempfile.TemporaryDirectory(prefix="chc-memory-") as tmp:
        path = Path(tmp)/"input.smt2"
        path.write_bytes(raw)
        for gib in limits:
            cmd = retry_command(method,path,gib)
            metrics, out, err, code = run.timed(cmd,tmp)
            item = run.parse(method, out, err, code, tmp)
            for k in ("reason","diagnostic"):
                item[k] = item[k].replace(tmp,"<tmp>").replace(str(run.ROOT),"<project>")
            rows.append(dict(sha256=h,method=method,gib=gib,cpus=sorted(os.sched_getaffinity(0)),
                             **metrics,**item))
    return rows


def retry_inputs(root):
    csv.field_size_limit(1 << 24)
    with (root/"single.csv").open() as f:
        rows = list(csv.DictReader(f))
    if len(rows)!=805*len(run.SINGLE):
        raise ValueError("finish the main comparison before diagnosis")
    return sorted((r["sha256"],r["method"]) for r in rows if r["status"]=="ERROR"
                  and r["method"] not in (E5,run.E4,"ice-dt"))


def rerun_errors(root, inputs, cpus):
    path = root/"memory.jsonl"
    done = set()
    if path.exists():
        for line in path.read_text().splitlines():
            r = json.loads(line)
            done.add((r["sha256"],r["method"],r["gib"]))
    jobs = []
    for i,(h,m) in enumerate(retry_inputs(root)):
        order = (2,1) if i%2 else (1,2)
        remaining = tuple(g for g in order if (h,m,g) not in done)
        if remaining:
            jobs.append((h,inputs[h],m,remaining))
    with path.open("a") as f:
        if jobs:
            for rows in run.blocks(jobs, [[c] for c in cpus[:4]], retry, {}):
                for row in rows:
                    f.write(json.dumps(row,separators=(",",":"))+"\n")
                f.flush()
    print("Native error pairs",len(jobs),flush=True)


def run_all(root, resume):
    info, proofs, errors = cohort()
    inputs = dict(run.chc26.load_dev())
    meta = json.loads((root/"config.json").read_text())
    cpus = meta["cpus"]
    if inputs.keys() != info.keys() or meta != run.config(cpus):
        raise ValueError("experiment configuration mismatch")
    cfg = root/"probes.json"
    if cfg.exists():
        if not resume or json.loads(cfg.read_text()) != config(meta):
            raise ValueError("choose a new folder or resume an identical study")
    else:
        cfg.write_text(json.dumps(config(meta), indent=2)+"\n")
    # Dedicated CPUs for native memory controls when the two long-running
    # four-engine jobs need only eight of the available logical CPUs.
    from concurrent.futures import ThreadPoolExecutor
    with run.snapshots() as packages, ThreadPoolExecutor(1) as auxiliary:
        retries = None
        for name, groups, tasks in schedule(cpus, inputs, proofs, errors):
            if name=="team" and len(cpus)>=12:
                groups = groups[:2]
                retries = auxiliary.submit(rerun_errors, root, inputs, cpus[8:12])
            path = root/(name+".jsonl")
            previous = set()
            if path.exists():
                for line in path.read_text().splitlines():
                    row = json.loads(line)
                    key = row["sha256"], row["mode"]
                    if key in previous:
                        raise ValueError("duplicate observation")
                    previous.add(key)
            pending = []
            for h,raw,modes in tasks:
                need = tuple(m for m in modes if (h,m) not in previous)
                if need:
                    pending.append((h,raw,need))
            if not pending:
                continue
            with path.open("a") as f:
                for n, results in enumerate(run.blocks(pending, groups, job, packages), 1):
                    for row in results:
                        f.write(json.dumps(row, separators=(",", ":"))+"\n")
                    f.flush()
                    if n % 10 == 0 or n == len(pending):
                        print(name, n, "of", len(pending), flush=True)

        if retries is None:
            rerun_errors(root, inputs, cpus)
        else:
            retries.result()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=run.OUT)
    parser.add_argument("--resume", action="store_true")
    args = parser.parse_args()
    run_all(args.output, args.resume)
