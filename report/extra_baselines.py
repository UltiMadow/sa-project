"""Separate runner for the three external additions. Never load reference labels in a worker."""
import argparse
from collections import deque
from contextlib import ExitStack, contextmanager
import csv
import hashlib
import json
import os
from pathlib import Path
import re
import selectors
import subprocess
import tempfile
import time
import zipfile
from unittest.mock import patch

from evaluation import guarded_batch as batch, guarded_journal as journal, guarded_timer as timer
from evaluation import batch_clock as clock, formal_dev as dev
from evaluation import chc26, windows_clock

ROOT = dev.ROOT
BASE = ROOT / "build/extension"
TOOLS = BASE / "tools"
METHODS = ("loat", "golem-portfolio", "mucyc")
AS = 1 << 30
MU = "config/solver/mucyc_chc_comp_returnF_mbp0_indNF.json"
ARCHIVES = {
    "loat-release.zip": "dfa691e615e5c33a95878bc3e395e21ffc351a2c7f28657f5d312b9639d70b24",
    "mucyc.zip": "f222eda1a788a8c4554c50bdd386f29d01fe0522e97c07e5278fed4972483577",
}


def verify_tools(install=False):
    for name, digest in ARCHIVES.items():
        archive = TOOLS / name
        dev.frozen.digest(archive, digest)
        with zipfile.ZipFile(archive) as z:
            for item in z.infolist():
                dest = (TOOLS / item.filename).resolve()
                if not dest.is_relative_to(TOOLS.resolve()) or item.external_attr >> 28 == 10:
                    raise ValueError("unexpected archive member")
                if item.is_dir():
                    continue
                data = z.read(item)
                if install and not dest.exists():
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    dest.write_bytes(data)
                    dest.chmod(0o755 if item.external_attr >> 16 & 0o111 else 0o644)
                if dest.read_bytes() != data:
                    raise ValueError("modified executable or configuration: " + item.filename)


def command(method, path):
    if method == "golem-portfolio":
        return dev.run.command(method, {}, path)
    if method == "loat":
        cmd = [TOOLS / "LoAT/loat.sh", "lia_lin", path]
    elif method == "mucyc":
        cmd = [TOOLS / "coar/coar.sh", "-c", TOOLS / "coar" / MU, "-p", "pcsp", path]
    else:
        raise ValueError(method)
    return ["prlimit", "--core=0", f"--as={AS}", "--", *cmd]


def parse(method, out, err, code, tmp):
    if method not in METHODS:
        raise ValueError(method)
    lines = [s.strip() for s in out.decode(errors="replace").splitlines() if s.strip()]
    kwargs = dict(output=out.decode(errors="replace").strip()[:2048],
                  diagnostic=err.decode(errors="replace").replace(str(tmp), "<tmp>")[:300])
    if code is None:
        return dict(**kwargs, status="TIMEOUT", reason="wall time limit")
    if code:
        return dict(**kwargs, status="ERROR", reason=f"exit {code}")
    raw = "\n".join(lines)
    engine = ""
    if method == "loat":
        # The release script prints the result, dependency versions and the winner.
        if (len(lines) < 2 or lines[0] not in ("sat", "unsat")
                or not re.fullmatch(r"solved by (adcli|trlfl|abmci|kind|trli|trlfr)", lines[-1])
                or any(not s.startswith(("LoAT:", "Yices:", "build mode:", "build arch:",
                                         "build date:", "SwInE:")) for s in lines[1:-1])):
            return dict(**kwargs, status="ERROR", reason="invalid LoAT response")
        raw, engine = lines[0], lines[-1].split()[-1]
    ans = dev.run.base.native("golem" if method == "golem-portfolio" else "spacer", raw)
    return dict(**kwargs, **ans, winner=engine)


def check_idle(row):
    # Only LoAT polls once per second. A long idle delay in another
    # tool may indicate contention for a pinned logical CPU.
    if row["method"] != "loat" and row["raw_ms"] - row["cpu_ms"] >= 1000:
        raise RuntimeError("excessive process tree idle time on CPU " + str(row["cpu"]))


def inputs(plan):
    folder = chc26.src.ARCHIVE
    rows = chc26.read_rows(folder)
    chc26.validate(rows)
    meta, slots = {}, {}
    for name, filename in (("dev", "formal-dev/comparison.csv"), ("holdout", "formal-holdout/observations.csv")):
        spec = plan["cohort"][name]
        if chc26.src.sha(chc26.split_bytes(rows, name)) != spec["sha256"]:
            raise ValueError("changed cohort")
        selected = {r["sha256"]: r for r in rows if r["split"] == name and not r["duplicate_of"]}
        if len(selected) != spec["size"] or meta.keys() & selected.keys():
            raise ValueError("unexpected partition")
        meta.update(selected)
        with (folder / filename).open() as f:
            for r in csv.DictReader(f):
                h, c = r["sha256"], int(r["cpu"])
                if h not in selected or c not in dev.CPUS or slots.setdefault(h, c) != c:
                    raise ValueError("missing original slot")
    if meta.keys() != slots.keys() or len(meta) != 1151:
        raise ValueError("unexpected tasks")
    return meta, slots


def queues(ids, slots):
    plan = {c: deque() for c in dev.CPUS}
    for i, h in enumerate(sorted(ids)):
        j = i % len(METHODS)
        for k, m in enumerate(METHODS[j:] + METHODS[:j]):
            plan[slots[h]].append((h, m, k))
    return plan


def delegated_group():
    path = Path("/sys/fs/cgroup") / Path("/proc/self/cgroup").read_text().strip().split("::")[1].lstrip("/")
    if not path.name.endswith(".scope") or not path.name.startswith("run-"):
        raise RuntimeError("use systemd-run --user --scope -p Delegate=yes")
    master = path / "driver"
    master.mkdir()
    (master / "cgroup.procs").write_text(str(os.getpid()))
    (path / "cgroup.subtree_control").write_text("+memory +cpu")
    return path


class Group:
    def __init__(self, parent, slot):
        self.path = parent / f"slot{slot}"
        self.path.mkdir()
        for key, value in (("memory.max", AS), ("memory.swap.max", 0), ("memory.oom.group", 1)):
            (self.path / key).write_text(str(value))
            if int((self.path / key).read_text()) != value:
                raise ValueError(key)

    def enter(self):
        # The event loop has one thread. Every process forked by the solver
        # inherits both the cgroup and the CPU set of the launcher.
        (self.path / "cgroup.procs").write_text("0")

    def kill(self):
        (self.path / "cgroup.kill").write_text("1")

    def stop(self):
        # The parent must be reaped before waiting for a vacant leaf.
        # cgroup.events may still report dying processes. Only live PIDs
        # keep this leaf busy, and rmdir below also enforces emptiness.
        self.kill()
        deadline = time.monotonic() + 2
        while (self.path / "cgroup.procs").read_text().strip():
            if time.monotonic() > deadline:
                raise RuntimeError("cgroup did not drain")
            time.sleep(.0005)

    def close(self):
        self.stop()
        self.path.rmdir()

    def stats(self):
        def counters(file):
            return dict(line.split() for line in (self.path / file).read_text().splitlines())
        return (int(counters("cpu.stat")["usage_usec"]) / 1000,
                int((self.path / "memory.peak").read_text()) // 1024,
                int(counters("memory.events")["oom_kill"]))


class ExternalJob(timer.Job):
    def __init__(self, slot, job, raw, packages, selector, log):
        self.slot, self.job, self.stack, self.proc = slot, job, ExitStack(), None
        h, method, _ = job
        try:
            self.tmp = self.stack.enter_context(tempfile.TemporaryDirectory(prefix="loopinv-"))
            path = Path(self.tmp) / "input.smt2"
            path.write_bytes(raw)
            self.out, self.err = (self.stack.enter_context(tempfile.TemporaryFile()) for _ in range(2))
            self.group = Group(packages["cg"], slot)
            self.stack.callback(self.group.close)
            base = command(method, path)
            if base[0] != "prlimit" or f"--as={AS}" not in base:
                raise ValueError("missing address-space limit")
            cmd = ["taskset", "-c", str(slot), "prlimit", "--cpu=11", *base[1:]]
            env = dict(os.environ, TMPDIR=self.tmp, OMP_NUM_THREADS="1", OPENBLAS_NUM_THREADS="1")
            self.start = log.record("launch", cpu=slot, job=job)
            self.deadline = self.start[clock.TIMER] + clock.LIMIT_MS * clock.MS
            self.proc = subprocess.Popen(cmd, cwd=self.tmp, stdin=subprocess.DEVNULL, stdout=self.out,
                                         stderr=self.err, start_new_session=True, env=env,
                                         preexec_fn=self.group.enter)
            fd = timer.pidfd(self.proc.pid)
            self.stack.callback(os.close, fd)
            selector.register(fd, selectors.EVENT_READ, slot)
            self.stack.callback(selector.unregister, fd)
        except BaseException:
            self.close()
            raise

    def finish(self, ready, log, packages):
        if not ready:
            self.group.kill()
            stop = clock.sample()  # Cut off the whole tree at the deadline.
        rc = self.proc.wait()
        if ready:
            stop = clock.sample()
        self.group.stop()
        cpu_ms, peak, oom = self.group.stats()
        ms = (stop[clock.TIMER] - self.start[clock.TIMER]) / clock.MS
        code = rc if ms < clock.LIMIT_MS else None
        self.out.seek(0)
        self.err.seek(0)
        h, m, k = self.job
        ans = parse(m, self.out.read(), self.err.read(), code, self.tmp)
        if oom and code is not None:
            ans = dict(status="ERROR", reason="group memory limit", output=ans["output"])
        row = dict(sha256=h, method=m, cpu=self.slot, order=k, exit_code=code, wait_code=rc,
                   cpu_ms=cpu_ms, raw_ms=round(ms, 3), elapsed_ms=round(min(clock.LIMIT_MS, ms), 3),
                   peak_kib=peak, oom_kills=oom, **ans)
        check_idle(row)
        log.record("result", now=stop, row=row)


@contextmanager
def adapter(slots):
    # Process trees can be idle (the official LoAT script polls with sleep 1).
    # Keep raw wall timeout, host/stall checks and excess-CPU check. Report
    # LoAT idle gaps separately. check_idle guards the other two tools.
    with patch.dict(clock.POLICY, cpu_gap_ms=clock.LIMIT_MS + clock.POLICY["overrun_ms"]), \
            patch.object(journal, "METHODS", METHODS), patch.object(timer, "Job", ExternalJob), \
            patch.object(journal, "queues", lambda ids: queues(ids, slots)), \
            patch.object(dev, "NATIVE", set(METHODS)), patch.object(dev, "parse", parse):
        yield


def main():
    cli = argparse.ArgumentParser()
    cli.add_argument("action", choices=["install", "pilot", "run", "resume", "review"])
    cli.add_argument("name", nargs="?", default="main")
    args = cli.parse_args()
    verify_tools(args.action == "install")
    if args.action == "install":
        return
    if not re.fullmatch("[a-zA-Z0-9_-]+", args.name) or os.sched_getaffinity(0) != set(dev.CPUS):
        raise ValueError("use taskset -c 0-7 and a simple batch name")
    commit = batch.check_tag()
    plan = dev.frozen.read_plan()
    batch.preflight(plan)
    with dev.frozen.package():
        pass
    meta, slots = inputs(plan)
    pilot = args.action == "pilot"
    if pilot:
        raw = dev.dry_inputs(batch.raw_inputs(meta))
        slots = {h:i for i,h in enumerate(sorted(raw))}
    else:
        raw = batch.raw_inputs(meta)
    folder = BASE / ("pilot" if pilot else "runs") / args.name
    cfg = batch.protocol(plan, raw, final=False)
    cfg.update(kind="external-pilot" if pilot else "external-extension", methods=list(METHODS),
               partition=plan["cohort"], slot="archived CPU" if not pilot else "one case per CPU",
               rotation="sorted sha256 index modulo 3", base_driver_commit=commit,
               extension_sha256=dev.run.base.sha(Path(__file__)), archives=ARCHIVES,
               cgroup=dict(memory_max=AS, swap_max=0, oom_group=1),
               commands={m:list(map(str,command(m,Path("input.smt2")))) for m in METHODS})
    with adapter(slots):
        cfg.update(policy=dict(clock.POLICY), report_idle_gap_ms=1000, polling_exception=["loat"])
        if args.action != "review":
            if args.action == "resume":
                journal.restore(folder, cfg, raw, "PAUSED")
            elif folder.exists():
                raise FileExistsError(folder)
            packages = {"cg": delegated_group()}
            with windows_clock.monitor() as probe, timer.graceful_stop() as pause:
                clock.warmup(probe)
                print("Starting", len(raw)*len(METHODS), "jobs", flush=True)
                with journal.session(folder, cfg, raw, probe, args.action == "resume") as log:
                    timer.dispatch(log, raw, packages, pause)
                if log.audit.status == "PAUSED":
                    return
        audit = journal.restore(folder, cfg, raw)
        if audit.count != len(METHODS)*len(raw):
            raise ValueError("incomplete benchmark")
        for cases in audit.data.values():
            for r in cases.values():
                check_idle(r)
        if pilot:
            for h, cases in audit.data.items():
                for m, r in cases.items():
                    print(h[:9], m, r["status"], r["elapsed_ms"], r["reason"][:120], r.get("diagnostic", "")[:80])
        print("Verified", audit.count, "observations, warnings:", len(audit.warnings))


if __name__ == "__main__":
    main()