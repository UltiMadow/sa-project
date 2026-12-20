"""Independent Linux clock checks for the formal CHC runner. No solver code."""
import math
import time

MS = 1_000_000
LIMIT_MS = 10_000
TIMER = 3  # MONOTONIC_RAW, independently checked against Windows uptime
POLICY = {
    "poll_ms": 100, "heartbeat_ms": 1000, "suspend_ms": 250,
    "realtime_ms": 500, "max_step_ms": 5000, "raw_jump_ms": 250, "overrun_ms": 250,
    "host_poll_ms": 200, "host_gap_ms": 1000, "preflight_s": 3,
    "cpu_gap_ms": 1000, "cpu_excess_ms": 250,
}


class TimingFault(ValueError):
    def __init__(self, kind, **details):
        self.kind, self.details = kind, details
        super().__init__(f"{kind} {details}")


def sample():
    # CLOCK_BOOTTIME includes Linux suspend. On WSL a paused VM can instead
    # appear as a realtime step, even when boot and monotonic stay together.
    return [time.monotonic_ns(), time.time_ns(), time.clock_gettime_ns(time.CLOCK_BOOTTIME),
            time.clock_gettime_ns(time.CLOCK_MONOTONIC_RAW)]


def check(previous, now, *, heartbeat=True, monitored=False):
    for stamp in (previous, now):
        if len(stamp) != 4 or any(type(t) is not int or t < 0 for t in stamp):
            raise TimingFault("bad-clock-sample")
    mono, real, boot, raw = [b-a for a,b in zip(previous, now)]
    if min(mono,boot,raw)<0:
        raise TimingFault("clock-reversed", intervals_ns=[mono,real,boot,raw])
    for kind, delta, key in (("suspend-gap",boot-mono,"suspend_ms"),
                             ("realtime-step",real-mono,"realtime_ms"),
                             ("raw-clock-step",raw-mono,"raw_jump_ms")):
        # WSL can step wall time or slew MONOTONIC while RAW matches Windows.
        # A monitored segment must also pass independent host checks through seal.
        if monitored and (key=="realtime_ms" or (not heartbeat and key=="raw_jump_ms")):
            key = "max_step_ms"
        if abs(delta) >= POLICY[key]*MS:
            raise TimingFault(kind, delta_ms=delta/MS)
    if heartbeat and max(mono,raw) >= POLICY["heartbeat_ms"]*MS:
        raise TimingFault("heartbeat-stall", gap_ms=max(mono,raw)/MS)
    return raw/MS


def check_segment(start, now):
    # Also detect several short pauses inside a continuous segment. RAW can drift
    # vs. a disciplined clock over a long batch, so compare it on shorter spans.
    gap = (now[2]-start[2])-(now[0]-start[0])
    if abs(gap) >= POLICY["suspend_ms"]*MS:
        raise TimingFault("cumulative-suspend", delta_ms=gap/MS)


def check_run(start, stop, cpu_ms):
    ms = check(start, stop, heartbeat=False, monitored=True)
    if type(cpu_ms) not in (float,int) or not math.isfinite(cpu_ms) or cpu_ms < 0 or ms <= 0:
        raise TimingFault("invalid-accounting")
    if ms > LIMIT_MS + POLICY["overrun_ms"]:
        raise TimingFault("late-reaping", raw_ms=ms)
    if cpu_ms-ms > POLICY["cpu_excess_ms"] or ms-cpu_ms > POLICY["cpu_gap_ms"]:
        raise TimingFault("cpu-disagreement", raw_ms=ms, cpu_ms=cpu_ms)
    return ms


def historical(events):
    """Legacy F2 has only sporadic wall/monotonic readings. Never infer heartbeats."""
    for a,b in zip(events,events[1:]):
        if "seconds" not in a or "seconds" not in b:
            continue
        delta = (b["time"]-a["time"])-(b["seconds"]-a["seconds"])
        if abs(delta)*1000 >= POLICY["realtime_ms"]:
            yield a["completed"],b["completed"],round(delta,3)


def check_host(previous, current, *, segment=False):
    """Compare elapsed milliseconds across guest and host, never their epochs."""
    before, old = previous
    after, new = current
    if len(new)!=2 or any(type(n) is not int or n<0 for n in new):
        raise TimingFault("bad-host-sample")
    tick, awake = [y-x for x,y in zip(old,new)]
    guest = (after[TIMER]-before[TIMER])/MS
    if min(tick,awake)<0:
        raise TimingFault("host-clock-reversed")
    if abs(tick-awake)>=POLICY["suspend_ms"]:
        raise TimingFault("host-suspend-gap", tick_ms=tick, awake_ms=awake)
    if abs(tick-guest)>=POLICY["raw_jump_ms"]:
        raise TimingFault("host-guest-disagreement", tick_ms=tick, guest_ms=guest)
    if not segment and max(guest,tick)>=POLICY["host_gap_ms"]:
        raise TimingFault("host-sample-stall", tick_ms=tick, guest_ms=guest)


def warmup(probe):
    host = probe()
    start = prev = sample()
    anchor = start,host
    while (prev[TIMER]-start[TIMER]) < POLICY["preflight_s"]*1_000*MS:
        time.sleep(POLICY["poll_ms"]/1000)
        new = probe()
        now = sample()
        check_host((prev,host),(now,new))
        check_host(anchor,(now,new),segment=True)
        check(prev,now,monitored=True)
        check(start,now,heartbeat=False,monitored=True)
        prev, host = now,new
