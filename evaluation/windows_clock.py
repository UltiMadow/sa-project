"""Persistent, read-only Windows uptime probe for the frozen WSL host."""
from contextlib import contextmanager
import os
import select
import subprocess
import time

from . import batch_clock as clock


# The two counters differ in how they account for sleep and hibernation.
# Keep one process and exchange only an empty line and two decimal integers.
COMMAND = r"""
$ErrorActionPreference = 'Stop'
Add-Type -TypeDefinition @'
using System;
using System.Runtime.InteropServices;
public static class LoopInvClock {
    [DllImport("kernel32.dll")]
    public static extern ulong GetTickCount64();
    [DllImport("kernel32.dll")]
    public static extern bool QueryUnbiasedInterruptTime(out ulong time);
    public static void Serve() {
        while (Console.ReadLine() != null) {
            ulong awake;
            if (!QueryUnbiasedInterruptTime(out awake)) throw new InvalidOperationException();
            Console.WriteLine("{0} {1}", GetTickCount64(), awake / 10000);
        }
    }
}
'@
[LoopInvClock]::Serve()
"""


@contextmanager
def monitor():
    with subprocess.Popen(["powershell.exe","-NoProfile","-NonInteractive","-Command",COMMAND],
                          stdin=subprocess.PIPE,stdout=subprocess.PIPE,bufsize=0,cwd="/mnt/c") as proc:
        def request(timeout=0.25):
            os.write(proc.stdin.fileno(),b"\n")
            line = b""
            until = time.monotonic()+timeout
            while not line.endswith(b"\n"):
                left = until-time.monotonic()
                if left<=0 or not select.select([proc.stdout],[],[],left)[0]:
                    raise clock.TimingFault("host-clock-unavailable")
                chunk = os.read(proc.stdout.fileno(),128)
                if not chunk or len(line)+len(chunk)>128:
                    raise clock.TimingFault("bad-host-response")
                line += chunk
            parts = line.split()
            if len(parts)!=2 or not all(p.isdigit() for p in parts):
                raise clock.TimingFault("bad-host-response")
            return list(map(int,parts))
        try:
            request(timeout=10)
            yield request
        finally:
            proc.stdin.close()
            try:
                proc.wait(timeout=2)
            except subprocess.TimeoutExpired:
                proc.kill()
