"""Eight single-core subprocess slots, monitored by a single Linux event loop."""
from contextlib import ExitStack, contextmanager
import ctypes
import os
from pathlib import Path
import selectors
import signal
import subprocess
import tempfile

from . import batch_clock as clock, formal_dev as dev
from .guarded_journal import CPU


def pidfd(pid):
    if hasattr(os,"pidfd_open"):
        return os.pidfd_open(pid)
    fd = ctypes.CDLL(None,use_errno=True).pidfd_open(pid,0)
    if fd<0:
        raise OSError(ctypes.get_errno(),"pidfd_open failed")
    return fd


def kill_group(pid):
    try:
        os.killpg(pid,signal.SIGKILL)
    except ProcessLookupError:
        pass


class Job:
    def __init__(self, slot, job, raw, packages, selector, log):
        self.slot, self.job = slot,job
        h,m,_ = job
        self.stack = ExitStack()
        self.proc = None
        try:
            self.tmp = self.stack.enter_context(tempfile.TemporaryDirectory(prefix="loopinv-"))
            path = Path(self.tmp)/"input.smt2"
            path.write_bytes(raw)
            self.out, self.err = (self.stack.enter_context(tempfile.TemporaryFile()) for _ in range(2))
            base = dev.command(m,packages,path)
            if base[0]!="prlimit":
                raise ValueError("expected a resource-limited command")
            # Secondary OS backstop if the supervising VM clock stalls.
            cmd = ["taskset","-c",str(slot),"prlimit","--cpu=11",*base[1:]]
            self.start = log.record("launch",cpu=slot,job=job)
            self.deadline = self.start[clock.TIMER]+clock.LIMIT_MS*clock.MS
            self.proc = subprocess.Popen(cmd,cwd=self.tmp,stdin=subprocess.DEVNULL,stdout=self.out,
                                         stderr=self.err,start_new_session=True)
            fd = pidfd(self.proc.pid)
            self.stack.callback(os.close,fd)
            selector.register(fd,selectors.EVENT_READ,slot)
            self.stack.callback(selector.unregister,fd)
        except BaseException:
            self.close()
            raise

    def close(self):
        if self.proc is not None and self.proc.returncode is None:
            kill_group(self.proc.pid)
            self.proc.wait()
        self.stack.close()

    def finish(self,ready,log,packages):
        proc = self.proc
        if not ready:
            kill_group(proc.pid)
        _,status,usage = os.wait4(proc.pid,0)
        stop = clock.sample()
        proc.returncode = os.waitstatus_to_exitcode(status)
        kill_group(proc.pid)
        cpu_ms = round(1000*(usage.ru_utime+usage.ru_stime),3)
        ms = (stop[clock.TIMER]-self.start[clock.TIMER])/clock.MS
        code = proc.returncode if ms < clock.LIMIT_MS else None
        self.out.seek(0)
        self.err.seek(0)
        h,m,k = self.job
        answer = dev.parse(m,self.out.read(),self.err.read(),code,self.tmp)
        for key in ("reason","diagnostic","output"):
            if key in answer:
                for prefix in (self.tmp,*(pkg.parent for pkg in packages.values()),dev.ROOT):
                    answer[key] = answer[key].replace(str(prefix),"<path>")
        row = dict(sha256=h,method=m,cpu=self.slot,order=k,exit_code=code,wait_code=proc.returncode,
                   cpu_ms=cpu_ms,raw_ms=round(ms,3),elapsed_ms=round(min(clock.LIMIT_MS,ms),3),
                   peak_kib=usage.ru_maxrss,**answer)
        log.record("result",now=stop,row=row)


@contextmanager
def graceful_stop():
    requested = []
    def pause(sig, frame):
        requested.append(sig)
    handlers = {sig:signal.signal(sig,pause) for sig in (signal.SIGINT,signal.SIGTERM)}
    try:
        yield requested
    finally:
        for sig,old in handlers.items():
            signal.signal(sig,old)


def dispatch(log, inputs, packages, pause):
    """A stop request drains in-flight work. Any integrity fault kills it."""
    running = {}
    audit = log.audit
    with selectors.DefaultSelector() as selector:
        try:
            while True:
                for cpu in CPU:
                    if pause:
                        break
                    if cpu not in running and audit.pending[cpu]:
                        job = audit.pending[cpu][0]
                        running[cpu] = Job(cpu,job,inputs[job[0]],packages,selector,log)
                if not running:
                    log.record("pause" if pause and any(audit.pending.values()) else "seal")
                    return
                next_end = min(j.deadline for j in running.values())
                left = max(0,next_end-clock.sample()[clock.TIMER])
                timeout = min(clock.POLICY["poll_ms"]/1000,left/1e9)
                ready = {key.data for key,_ in selector.select(timeout)}
                now = log.record("heartbeat")
                for c,job in list(running.items()):
                    if c in ready or job.deadline<=now[clock.TIMER]:
                        job.finish(c in ready,log,packages)
                        job.close()
                        del running[c]
                        if audit.count % 100==0:
                            print("Recorded",audit.count,flush=True)
        finally:
            for job in running.values():
                job.close()
