"""Frozen 13-method, eight-slot comparison. Only the CHC development partition."""
import argparse
from collections import Counter, defaultdict
from contextlib import contextmanager
import csv
import hashlib
import json
import math
import os
from pathlib import Path
import platform
import sys
import tempfile
import time

from . import chc_freeze as frozen, chc_strong as run, pinned

ROOT = frozen.ROOT
PREVIOUS = ROOT / "benchmarks/chc26/handoff-context/retest.csv"
MAIN = frozen.METHOD
BMC = "Incremental BMC"
INTERNAL = [*frozen.DEV_ONLY[:-1], MAIN]
METHODS = frozen.DEV_ONLY + frozen.COMPARISON
NATIVE = {"spacer", "golem-spacer", "eldarica"}
CPUS = list(range(8))
P, V = "PROVED", "VIOLATED"
STATES = (P, V, "UNKNOWN", "TIMEOUT", "UNSUPPORTED", "ERROR")
DRY = ("0048ad4687", "01940726b6", "01b4504a1e", "025ad5cb4c", "0513e3f0cf", "05502807f8")
DEMOS = ("location_switch", "multi_phase_unsafe")


def ids_digest(ids):
    return hashlib.sha256("".join(h+"\n" for h in sorted(ids)).encode()).hexdigest()


def previous():
    with PREVIOUS.open() as f:
        rows = list(csv.DictReader(f))
    fixed = {r["sha256"] for r in rows if r["fixed"] == "1"}
    panel = {r["sha256"] for r in rows}
    if (len(fixed), len(panel)) != (40, 43):
        raise ValueError("changed stability panel")
    return fixed, panel


def panel(data):
    _, prior = previous()
    if not prior <= data.keys():
        raise ValueError("missing prior development cases")
    return sorted(prior | {h for h, rows in data.items()
                           if len({rows[m]["status"] for m in INTERNAL}) > 1})


def dry_inputs(dev):
    selected = {h: raw for h, raw in dev.items() if h.startswith(DRY)}
    for name in DEMOS:
        raw = (ROOT/"examples"/(name+".smt2")).read_bytes()
        selected[hashlib.sha256(raw).hexdigest()] = raw
    if len(selected) != len(CPUS):
        raise ValueError("wrong smoke sample")
    return selected


def schedule(keys, trial):
    if trial not in (-1, 0, 1, 2) or len(keys) != len(set(keys)):
        raise ValueError("unexpected trial or duplicate key")
    methods = INTERNAL if trial > 0 else METHODS
    order = {}
    for i, h in enumerate(sorted(keys)):
        start = (i + max(0, trial)) % len(methods)
        order[h] = methods[start:] + methods[:start]
    return order


def protocol(plan, keys, trial):
    return dict(kind="smoke" if trial < 0 else "dev" if trial == 0 else "stability",
                trial=trial, count=len(keys), ids=ids_digest(keys), partition=plan["cohort"]["dev"],
                methods=INTERNAL if trial > 0 else METHODS, resource=plan["budget"],
                release=plan["release"], tools=plan["tools"], workers=plan["worker_sha256"],
                driver=run.base.sha(Path(__file__)), freeze=run.base.sha(Path(frozen.__file__)),
                manifest=run.base.sha(frozen.MANIFEST), prior=run.base.sha(PREVIOUS))


def host():
    model = next(x.split(":", 1)[1].strip() for x in Path("/proc/cpuinfo").read_text().splitlines()
                 if x.startswith("model name"))
    return dict(python=platform.python_version(), platform=platform.platform(), cpu=model)


@contextmanager
def packages():
    with frozen.package() as main, pinned.package(commit=run.COMMIT, source_sha256=run.SOURCE) as ice:
        yield {MAIN: main, run.E5: ice}


def command(method, pkgs, path):
    if method in INTERNAL or method == BMC:
        return ["prlimit", "--core=0", f"--as={run.base.LIMIT_AS}", "--", sys.executable,
                "-I", "-B", run.layers.__file__, "--worker", method, pkgs[MAIN], path,
                str(run.base.LIMIT_MS)]
    if method not in METHODS:
        raise ValueError(method)
    return run.command(method, pkgs, path)


def parse(method, out, err, code, tmp):
    worker = run.E5 if method in INTERNAL or method == BMC else method
    try:
        result = run.parse(worker, out, err, code, tmp)
        if result.get("status") not in STATES:
            raise ValueError("invalid worker status")
    except (ValueError, TypeError, AttributeError):
        result = dict(status="TIMEOUT" if code is None else "ERROR",
                      reason="invalid worker record", diagnostic=err.decode(errors="replace")[:240])
    if method in NATIVE or result["status"] == "ERROR":
        result["output"] = out.decode(errors="replace").strip()[:512]
    return result


def validate_row(r, cpu):
    if (r["cpu"] != cpu or cpu not in CPUS or r["status"] not in STATES
            or not 0 < r["elapsed_ms"] <= 10000 or not math.isfinite(r["cpu_ms"])
            or r["cpu_ms"] < 0 or r["peak_kib"] < 0
            or (r["status"] == "TIMEOUT") != (r["exit_code"] is None)):
        raise ValueError("invalid limits, process status or CPU")
    if r["status"] in (P, V):
        if r["exit_code"] != 0 or not r.get("evidence"):
            raise ValueError("decision without evidence or successful exit")
        if r["method"] not in NATIVE and not r.get("certificate"):
            raise ValueError("missing certificate")
        if (r["method"], r["status"]) in (("ice-dt", V), (BMC, P)):
            raise ValueError("impossible directional result")


def job(h, raw, methods, offset, folder, pkgs):
    cpu, = os.sched_getaffinity(0)
    counts = Counter()
    with tempfile.TemporaryDirectory(prefix="loopinv-") as tmp, (folder/f"cpu{cpu}.jsonl").open("a") as f:
        path = Path(tmp)/"input.smt2"
        path.write_bytes(raw)
        for k, m in enumerate(methods[offset:], offset):
            cmd = command(m, pkgs, path)
            stats, stdout, stderr, code = run.timed(cmd, tmp)
            answer = parse(m, stdout, stderr, code, tmp)
            for key in ("reason", "diagnostic", "output"):
                if key in answer:
                    for p in (tmp, *(pkg.parent for pkg in pkgs.values()), ROOT):
                        answer[key] = answer[key].replace(str(p), "<path>")
            row = dict(sha256=h, method=m, cpu=cpu, order=k, exit_code=code, **stats, **answer)
            validate_row(row, cpu)
            f.write(json.dumps(row, separators=(",", ":")) + "\n")
            f.flush()
            counts[row["status"]] += 1
    return counts


def read(folder, order, *, partial=False):
    data = defaultdict(dict)
    for cpu in CPUS:
        file = folder/f"cpu{cpu}.jsonl"
        if not file.exists():
            continue
        with file.open() as f:
            for line in f:
                if not line.endswith("\n"):
                    raise ValueError("incomplete journal line")
                row = json.loads(line)
                validate_row(row, cpu)
                h, m = row["sha256"], row["method"]
                rows = data[h]
                i = len(rows)
                if (h not in order or m in rows or row["order"] != i
                        or i >= len(order[h]) or m != order[h][i]
                        or any(r["cpu"] != cpu for r in rows.values())):
                    raise ValueError("unexpected input, repeated method, order or slot")
                rows[m] = row
    if not partial and (data.keys() != order.keys()
                        or any(list(data[h]) != order[h] for h in order)):
        raise ValueError("incomplete measurements")
    return dict(data)


def measure(folder, dev, keys, trial, pkgs, plan, resume):
    order = schedule(keys, trial)
    cfg = dict(protocol(plan, keys, trial), host=host())
    folder.mkdir(parents=True, exist_ok=True)
    meta = folder/"config.json"
    if meta.exists():
        if not resume or json.loads(meta.read_text()) != cfg:
            raise ValueError("resume requires identical protocol, snapshots and environment")
    elif any(folder.iterdir()):
        raise ValueError("unidentified results")
    else:
        meta.write_text(json.dumps(cfg, indent=2)+"\n")
    existing = read(folder, order, partial=True)
    todo, partial = [], []
    for h, methods in order.items():
        old = existing.get(h, {})
        if len(old) < len(methods):
            task = (h, dev[h], methods, len(old), folder)
            if old:
                partial.append((next(iter(old.values()))["cpu"], task))
            else:
                todo.append(task)
    start = time.monotonic()
    done = len(keys) - len(todo) - len(partial)
    with (folder/"events.jsonl").open("a") as log:
        def event(**kwargs):
            line = dict(time=time.time(), load=os.getloadavg(), completed=done, **kwargs)
            log.write(json.dumps(line)+"\n")
            log.flush()
        event(action="start", retained=sum(map(len, existing.values())))
        # On recovery only the still missing suffix of an interrupted block is run.
        for cpu, task in partial:
            list(run.blocks([task], [[cpu]], job, pkgs))
            done += 1
        if todo:
            for _ in run.blocks(todo, [[c] for c in CPUS], job, pkgs):
                done += 1
                if done % 20 == 0 or done == len(keys):
                    seconds = round(time.monotonic()-start, 1)
                    event(action="progress", seconds=seconds)
                    print(folder.name, done, len(keys), seconds, flush=True)
        event(action="end", seconds=round(time.monotonic()-start, 3))
    result = read(folder, order)
    print(folder.name, Counter(r["status"] for rows in result.values() for r in rows.values()), flush=True)
    return result


def execute(folder, smoke, resume):
    plan = frozen.read_plan()
    frozen.check_tools(plan)
    if (host() != {k: plan["environment"][k] for k in host()}
            or (run.base.LIMIT_MS, run.base.LIMIT_AS, run.base.ROUNDS) != (10000, 1 << 30, 128)
            or run.COMMIT != plan["tools"]["ice_dt"]["commit"]
            or run.SOURCE != plan["tools"]["ice_dt"]["source_sha256"]):
        raise ValueError("unexpected benchmark host or tool configuration")
    inputs = list(run.chc26.load_dev())
    dev = dict(inputs)
    if len(dev) != len(inputs) or len(dev) != 805:
        raise ValueError("expected exactly 805 development inputs")
    with packages() as pkgs:
        if smoke:
            inputs = dry_inputs(dev)
            measure(folder, inputs, sorted(inputs), -1, pkgs, plan, resume)
            return
        data = measure(folder, dev, sorted(dev), 0, pkgs, plan, resume)
        keys = panel(data)
        for i in (1, 2):
            measure(folder/f"repeat{i}", dev, keys, i, pkgs, plan, resume)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("--smoke", action="store_true")
    parser.add_argument("--resume", action="store_true")
    args = parser.parse_args()
    execute(args.folder, args.smoke, args.resume)
