"""Fail-closed journal for one fixed, paired five-method measurement."""
from collections import deque
from contextlib import contextmanager
import fcntl
import json
import os
from pathlib import Path

from . import batch_clock as clock, formal_dev as dev

METHODS = tuple(dev.frozen.COMPARISON)
CPU = tuple(dev.CPUS)


def queues(ids):
    """An entire input stays on one CPU. 5 and 8 are coprime."""
    plan = {c:deque() for c in CPU}
    for i,h in enumerate(sorted(ids)):
        j = i % len(METHODS)
        for k,m in enumerate(METHODS[j:]+METHODS[:j]):
            plan[CPU[i%len(CPU)]].append((h,m,k))
    return plan


def check_result(row, start, end):
    cpu, m = row["cpu"],row["method"]
    ms = clock.check_run(start,end,row["cpu_ms"])
    dev.validate_row(row,cpu)
    if (type(row["wait_code"]) is not int or
            (row["exit_code"] is not None and row["wait_code"]!=row["exit_code"])):
        raise ValueError("inconsistent process exit code")
    if (row["raw_ms"] != round(ms,3) or row["elapsed_ms"] != round(min(ms,clock.LIMIT_MS),3)
            or (row["status"]=="TIMEOUT") != (ms >= clock.LIMIT_MS)):
        raise ValueError("inconsistent uncapped time or timeout")
    if m in dev.NATIVE and row["status"] in (dev.P,dev.V):
        parsed = dev.parse(m,row["output"].encode(),b"",0,"<tmp>")
        if any(parsed[k]!=row[k] for k in ("status","evidence")):
            raise ValueError("invalid external evidence")
    elif row["status"]==dev.P and row["evidence"]!="rule-model":
        raise ValueError("invalid model evidence")
    elif row["status"]==dev.V and row["evidence"] not in ("trace","segments"):
        raise ValueError("invalid trace evidence")


class Audit:
    """Use identical checks during dispatch and offline verification."""
    def __init__(self, ids):
        self.pending = queues(ids)
        self.data = {h:{} for h in ids}
        self.active = {}
        self.status = "NEW"
        self.previous = self.anchor = None
        self.count = 0
        self.host = self.host_anchor = None
        self.warnings = []

    def accept(self, event):
        op, now = event["op"],event["clock"]
        boundary = self.status in ("NEW","PAUSED")
        if "host" in event:
            point = (now,event["host"])
            clock.check_host(point if boundary else self.host,point)
            if boundary:
                self.host_anchor = point
            clock.check_host(self.host_anchor,point,segment=True)
            self.host = point
        elif boundary or op in ("pause","seal") or now[clock.TIMER]-self.host[0][clock.TIMER]>=clock.POLICY["host_gap_ms"]*clock.MS:
            raise clock.TimingFault("missing-host-probe")
        if boundary:
            if op != ("start" if self.status=="NEW" else "resume"):
                raise ValueError("expected clean start or resume boundary")
            clock.check(now,now)
            self.anchor = now
            self.status = "RUNNING"
        elif self.status=="RUNNING":
            clock.check(self.previous,now,monitored=True)
            delta = (now[1]-self.previous[1])-(now[0]-self.previous[0])
            if abs(delta)>=clock.POLICY["realtime_ms"]*clock.MS:
                self.warnings.append((self.count,"realtime-step",delta/clock.MS))
            clock.check_segment(self.anchor,now)
            if op=="launch":
                c = event["cpu"]
                if (c in self.active or c not in CPU or not self.pending[c]
                        or self.pending[c][0] != tuple(event["job"])):
                    raise ValueError("incorrect input, method, slot or order")
                self.active[c] = now
            elif op=="result":
                row = event["row"]
                c = row["cpu"]
                if (c not in self.active or self.pending[c][0] !=
                        (row["sha256"],row["method"],row["order"])):
                    raise ValueError("unexpected or duplicate result")
                check_result(row,self.active[c],now)
                delta = (now[0]-self.active[c][0])-(now[clock.TIMER]-self.active[c][clock.TIMER])
                if abs(delta)>=clock.POLICY["raw_jump_ms"]*clock.MS:
                    self.warnings.append((self.count,"monotonic-slew",delta/clock.MS))
                self.pending[c].popleft()
                del self.active[c]
                self.data[row["sha256"]][row["method"]] = row
                self.count += 1
            elif op in ("pause","seal"):
                if self.active or (op=="seal" and any(self.pending.values())):
                    raise ValueError("incomplete batch or live jobs")
                self.status = "PAUSED" if op=="pause" else "SEALED"
            elif op!="heartbeat":
                raise ValueError("untrusted journal event")
        else:
            raise ValueError("extra event after terminal state")
        self.previous = now


def write_state(root, phase, count, **details):
    # Only PAUSED and SEALED carry a verifiable checkpoint.
    if phase in ("SEALED","PAUSED"):
        details.update(config=dev.run.base.sha(root/"config.json"),
                       journal=dev.run.base.sha(root/"journal.jsonl"))
    tmp = root/"state.tmp"
    with tmp.open("w") as f:
        json.dump(dict(phase=phase,count=count,**details),f,indent=2)
        f.write("\n")
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp,root/"state.json")


def restore(root, cfg, ids, required="SEALED"):
    if required not in ("PAUSED","SEALED"):
        raise ValueError("invalid checkpoint kind")
    state = json.loads((root/"state.json").read_text())
    if state["phase"]!=required:
        raise ValueError(f"expected {required}, got {state['phase']}; no partial scoring or retry")
    for key,path in (("config","config.json"),("journal","journal.jsonl")):
        dev.frozen.digest(root/path,state[key])
    if json.loads((root/"config.json").read_text())!=cfg:
        raise ValueError("protocol or environment changed")
    audit = Audit(ids)
    with (root/"journal.jsonl").open() as f:
        for line in f:
            if not line.endswith("\n"):
                raise ValueError("truncated journal")
            audit.accept(json.loads(line))
    if (audit.status!=required or audit.count!=state["count"] or
            list(map(list,audit.warnings))!=state["warnings"]):
        raise ValueError("invalid checkpoint")
    return audit


class Journal:
    def __init__(self,audit,stream,probe):
        self.audit, self.stream = audit,stream
        self.probe = probe
        self.last_attempt = None

    def record(self,op,*,now=None,**payload):
        if op in ("start","resume","pause","seal") or (op=="heartbeat" and
                clock.sample()[clock.TIMER]-self.audit.host[0][clock.TIMER] >= clock.POLICY["host_poll_ms"]*clock.MS):
            payload["host"] = self.probe()
        event = dict(op=op,clock=clock.sample() if now is None else now,**payload)
        if op in ("start","resume","seal","pause") or (op=="result" and self.audit.count%100==0):
            event["load"] = os.getloadavg()
        self.last_attempt = event
        self.audit.accept(event)
        self.stream.write(json.dumps(event,separators=(",",":"),allow_nan=False)+"\n")
        self.stream.flush()
        self.last_attempt = None
        return event["clock"]


@contextmanager
def session(root, cfg, ids, probe, resume=False):
    root = Path(root)
    if not resume:
        root.mkdir(parents=True,exist_ok=False)
    with (root/".lock").open("a") as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        if resume:
            audit = restore(root,cfg,ids,"PAUSED")
        else:
            (root/"config.json").write_text(json.dumps(cfg,indent=2)+"\n")
            audit = Audit(ids)
        write_state(root,"RUNNING",audit.count)
        with (root/"journal.jsonl").open("a") as f:
            log = Journal(audit,f,probe)
            try:
                log.record("resume" if resume else "start")
                yield log
                if audit.status not in ("PAUSED","SEALED"):
                    raise ValueError("batch stopped without checkpoint")
                os.fsync(f.fileno())
                write_state(root,audit.status,audit.count,warnings=audit.warnings)
            except BaseException as exc:
                details = dict(fault=getattr(exc,"kind",type(exc).__name__),
                               details=getattr(exc,"details",{}),message=str(exc)[:500],
                               previous=audit.previous,attempt=log.last_attempt,
                               active={c:audit.pending[c][0] for c in audit.active})
                write_state(root,"QUARANTINED",audit.count,**details)
                raise
