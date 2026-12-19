"""Frozen strong CHC baselines. Linux only, using exclusively the 805 dev IDs."""

import argparse
from concurrent.futures import ProcessPoolExecutor, as_completed
from contextlib import contextmanager
import csv
import ctypes
import gzip
import json
from multiprocessing import get_context
import os
from pathlib import Path
import platform
import resource
import select
import signal
import subprocess
import sys
import tempfile
from time import monotonic
import urllib.request

from . import chc26, chc_baseline as base, chc_layers as layers, chc_queries as old, pinned

ROOT = base.ROOT
OUT = ROOT / "build/chc26/strong"
ARCHIVE = ROOT / "benchmarks/chc26/strong"
E4, E5 = old.METHODS
COMMIT = "e6b5e89525004dc931137f54636d7723f55f640c"
SOURCE = "a20da7de693d728dada1e4383caf1743b936dbdda87512a440ccb8547d247509"
ENGINES = ("imc", "pdkind", "spacer", "split-tpa")
PORT = "golem-portfolio"
ELD = "eldarica"
SINGLE = (E5, "spacer", "golem-imc", E4, "golem-spacer", "ice-dt", "golem-pdkind",
          ELD, "golem-split-tpa")
METHODS = (*SINGLE, PORT)
TOOLS = ROOT / "build/chc26/strong-tools"
BINARY = TOOLS / "eld"
URL = "https://github.com/uuverifiers/eldarica/releases/download/v2.3/eldarica-x86-linux-static.gz"
GZ_SHA = "6815742c34e92d26b379006029eeeb1877757947206b5af9c2f7ff61a5e9440d"
ELD_SHA = "5e405473bef9c09b9f7253a42b2e7561148560c8ecdfbb487038d06bfa0014e3"
FIELDS = (*layers.FIELDS, "cpus", "order", "cpu_ms", "peak_kib", "diagnostic")
Z3 = Path(sys.executable).parent / "z3"
GOLEM = ROOT / "build/b22/tools/golem"


def install():
    TOOLS.mkdir(parents=True, exist_ok=True)
    archive = TOOLS / URL.split("/")[-1]
    if not archive.exists():
        with urllib.request.urlopen(URL, timeout=120) as reply:
            data = reply.read()
        import hashlib
        if hashlib.sha256(data).hexdigest() != GZ_SHA:
            raise ValueError("unrecognized Eldarica download")
        archive.write_bytes(data)
    if base.sha(archive) != GZ_SHA:
        raise ValueError("unexpected Eldarica archive")
    with tempfile.NamedTemporaryFile(dir=TOOLS, delete=False) as tmp:
        tmp.write(gzip.decompress(archive.read_bytes()))
    binary = Path(tmp.name)
    if base.sha(binary) != ELD_SHA:
        binary.unlink()
        raise ValueError("unexpected Eldarica executable")
    binary.chmod(0o755)
    binary.replace(BINARY)


@contextmanager
def snapshots():
    with pinned.package(commit=old.COMMIT, source_sha256=old.SOURCE) as e4, \
            pinned.package(commit=COMMIT, source_sha256=SOURCE) as e5:
        yield {E4: e4, E5: e5, "ice-dt": e5}


def config(cpus):
    from loopinv import golem
    golem.check_binary(GOLEM)
    if base.sha(BINARY) != ELD_SHA:
        raise ValueError("expected Eldarica 2.3 Linux static")
    return dict(frozen={E4: [old.COMMIT, old.SOURCE], E5: [COMMIT, SOURCE]},
                dev=chc26.PARTITIONS["dev"], upstream=chc26.src.REVISION,
                runner=base.sha(Path(__file__)), layers=base.sha(Path(layers.__file__)),
                baseline=base.sha(Path(base.__file__)), cpus=cpus, methods=list(METHODS),
                timeout_ms=base.LIMIT_MS, address_space_per_process=base.LIMIT_AS,
                z3=subprocess.check_output([Z3, "-version"], text=True).strip(),
                z3_sha=base.sha(Z3), golem=golem.VERSION, golem_sha=base.sha(GOLEM),
                eldarica="2.3", eld_sha=ELD_SHA, python=platform.python_version(),
                platform=platform.platform(), ice_dt_rounds=base.ROUNDS)


def command(method, packages, path):
    if method in (E4, E5):
        cmd = [sys.executable, "-I", "-B", layers.__file__, "--worker", method,
               packages[method], path, str(base.LIMIT_MS)]
    elif method == ELD:
        cmd = [BINARY, "-XX:ReservedAddressSpaceSize=800m", "-Xmx704m", "-horn",
               "-verifySolutions", path]
    elif method.startswith("golem-") and method in METHODS:
        engine = ",".join(ENGINES) if method == PORT else method[6:]
        cmd = [GOLEM, "-l", "QF_LIA", "--engine", engine, "--validate", path]
    elif method in ("spacer", "ice-dt"):
        return base.command(method, packages[E5], path, Z3, GOLEM)
    else:
        raise ValueError(method)
    return ["prlimit", "--core=0", f"--as={base.LIMIT_AS}", "--", *cmd]


def parse(method, raw, error, code, cwd):
    output = raw.decode(errors="replace").strip()
    info = {}
    if method in (E4, E5, "ice-dt") and output.startswith('{"import_ms":'):
        line, _, output = output.partition("\n")
        if line.endswith("}"):
            info = json.loads(line)
    diag = " ".join(error.decode(errors="replace").split()).replace(str(cwd), "<tmp>")[:240]
    if code is None:
        item = dict(status="TIMEOUT", reason="wall time limit")
    elif code:
        item = dict(status="ERROR", reason=f"exit {code}: " + " ".join(output.split())[:140])
    elif method in (E4, E5, "ice-dt"):
        try:
            item = json.loads(output)
        except json.JSONDecodeError:
            item = dict(status="ERROR", reason="invalid worker output")
    else:
        item = base.native("golem" if method.startswith("golem-") else "spacer", output)
        if method == ELD and item["status"] in ("PROVED", "VIOLATED"):
            item["evidence"] = "eldarica-verifySolutions"
    return dict(**info, **item, diagnostic=diag)


def timed(cmd, cwd, timeout_ms=base.LIMIT_MS):
    """Run in a dedicated pool worker. Reap even orphaned portfolio processes."""
    with tempfile.TemporaryFile() as out, tempfile.TemporaryFile() as err:
        start = monotonic()
        proc = subprocess.Popen(cmd, cwd=cwd, stdin=subprocess.DEVNULL, stdout=out,
                                stderr=err, start_new_session=True)
        # The Conda build of Python may omit os.pidfd_open even on recent Linux.
        fd = ctypes.CDLL(None, use_errno=True).pidfd_open(proc.pid, 0)
        if fd < 0:
            proc.kill()
            proc.wait()
            raise OSError(ctypes.get_errno(), "pidfd_open failed")
        try:
            left = max(0., timeout_ms/1000-(monotonic()-start))
            expired = not select.select([fd], [], [], left)[0]
            if expired:
                os.killpg(proc.pid, signal.SIGKILL)
            _, status, usage = os.wait4(proc.pid, 0)
        finally:
            os.close(fd)
        elapsed = (monotonic()-start)*1000
        proc.returncode = os.waitstatus_to_exitcode(status)
        # A winning engine might exit before its siblings.
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        cpu = usage.ru_utime + usage.ru_stime
        peak = usage.ru_maxrss
        while True:
            try:
                _, _, child = os.wait4(-proc.pid, 0)
            except ChildProcessError:
                break
            cpu += child.ru_utime + child.ru_stime
            peak = max(peak, child.ru_maxrss)
        out.seek(0)
        err.seek(0)
        code = proc.returncode if not expired and elapsed <= timeout_ms else None
        stats = dict(elapsed_ms=round(min(elapsed, timeout_ms), 3),
                     cpu_ms=round(1000*cpu, 3), peak_kib=peak)
        return stats, out.read(), err.read(), code


def init(queue):
    os.sched_setaffinity(0, queue.get())
    if ctypes.CDLL(None).prctl(36, 1, 0, 0, 0):  # PR_SET_CHILD_SUBREAPER
        raise OSError("cannot account for portfolio children")


def job(i, h, raw, methods, packages):
    cpus = ",".join(map(str, sorted(os.sched_getaffinity(0))))
    rows = []
    with tempfile.TemporaryDirectory(prefix="chc-strong-") as folder:
        path = Path(folder) / "input.smt2"
        path.write_bytes(raw)
        for k, method in enumerate(methods):
            stats, stdout, stderr, code = timed(command(method, packages, path), folder)
            item = parse(method, stdout, stderr, code, folder)
            for key in ("reason", "diagnostic"):
                for package in packages.values():
                    item[key] = item[key].replace(str(package.parent), "<snapshot>")
                item[key] = item[key].replace(str(folder), "<tmp>").replace(str(ROOT), "<project>")
            rows.append(dict(sha256=h, method=method, cpus=cpus, order=k, **stats, **item))
    return rows


def order(i):
    j = i % len(SINGLE)
    return SINGLE[j:] + SINGLE[:j]


def blocks(tasks, cpus, fn, packages):
    ctx = get_context("spawn")
    queue = ctx.Queue()
    for group in cpus:
        queue.put(group)
    with ProcessPoolExecutor(len(cpus), mp_context=ctx, initializer=init, initargs=(queue,)) as pool:
        jobs = [pool.submit(fn, *args, packages) for args in tasks]
        for result in as_completed(jobs):
            yield result.result()
    queue.close()


def run(root, workers, resume, smoke=False):
    cpus = sorted(os.sched_getaffinity(0))[:workers]
    if len(cpus) != workers or workers < 4:
        raise ValueError("at least four available logical CPUs required")
    cfg = config(cpus)
    if smoke:
        inputs = [(name, (ROOT/"examples"/(name+".smt2")).read_bytes())
                  for name in ("mixed_flag_unsafe", "location_switch", "multi_phase_unsafe")]
    else:
        inputs = sorted(chc26.load_dev())
        if len(inputs) != 805 or len(dict(inputs)) != 805:
            raise ValueError("wrong development set")
        root.mkdir(parents=True, exist_ok=True)
        metadata = root/"config.json"
        if metadata.exists():
            if not resume or json.loads(metadata.read_text()) != cfg:
                raise ValueError("resume requires identical configuration")
        elif any(root.iterdir()):
            raise ValueError("output directory is not empty")
        else:
            metadata.write_text(json.dumps(cfg, indent=2)+"\n")
    csv.field_size_limit(1 << 24)
    with snapshots() as packages:
        for batch, n in (("single", 1), ("portfolio", 4)):
            groups = [cpus[k:k+n] for k in range(0, workers-n+1, n)]
            path = root/(batch+".csv")
            done = {}
            if not smoke and path.exists():
                with path.open() as f:
                    for r in csv.DictReader(f):
                        done.setdefault(r["sha256"], []).append(r["method"])
            tasks = []
            for i,(h,raw) in enumerate(inputs):
                methods = (PORT,) if n==4 else order(i)
                if h not in done:
                    tasks.append((i,h,raw,methods))
                elif done[h] != list(methods):
                    raise ValueError("incomplete or duplicate block "+h)
            if len(done)+len(tasks) != len(inputs):
                raise ValueError("unexpected row")
            if not tasks:
                continue
            if smoke:
                for rows in blocks(tasks, groups, job, packages):
                    for r in rows:
                        print(r["sha256"], r["method"], r["status"], r["reason"][:60], r["diagnostic"][:60])
                continue
            with path.open("a", newline="") as f:
                writer = csv.DictWriter(f, FIELDS, lineterminator="\n")
                if not f.tell():
                    writer.writeheader()
                start = monotonic()
                for i, rows in enumerate(blocks(tasks, groups, job, packages), 1):
                    writer.writerows(rows)
                    f.flush()
                    if i % 20 == 0 or i == len(tasks):
                        print(batch, i+len(done), "of", len(inputs), "in", round(monotonic()-start, 1),
                              "s", flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=OUT)
    parser.add_argument("--workers", type=int, default=16)
    parser.add_argument("--resume", action="store_true")
    parser.add_argument("--smoke", action="store_true")
    parser.add_argument("--install", action="store_true")
    args = parser.parse_args()
    if args.install:
        install()
    else:
        run(args.output, args.workers, args.resume, args.smoke)
