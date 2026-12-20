import json
from unittest import TestCase
from unittest.mock import patch

from evaluation import batch_clock as c, guarded_journal as journal


def stamp(ms=0,real=0,boot=0,raw=0):
    return [int((ms+x)*c.MS) for x in (0,real,boot,raw)]


class ClockTests(TestCase):
    def test_recover_historical_window_from_sparse_f2_observations(self):
        path = journal.dev.ROOT/"benchmarks/chc26/formal-dev/events.jsonl"
        events = list(map(json.loads,path.read_text().splitlines()))
        gaps = list(c.historical(events))
        self.assertEqual(max(gaps,key=lambda r:abs(r[2])),(540,560,1550.525))
        self.assertEqual(len(gaps),32)

    def test_guest_clocks(self):
        for end,fault in [(stamp(104,boot=250),"suspend-gap"),(stamp(1010),"heartbeat-stall"),
                          (stamp(100,real=500),"realtime-step"),(stamp(100,raw=250),"raw-clock-step"),
                          ([0]*3,"bad-clock-sample"),(stamp(1),"clock-reversed")]:
            with self.subTest(fault=fault), self.assertRaisesRegex(c.TimingFault,fault):
                c.check(stamp(10),end)
        with self.assertRaisesRegex(c.TimingFault,"realtime-step"):
            c.check(stamp(2000),stamp(2100,real=-1080))

    def test_clock_slew_and_cumulative_pauses(self):
        self.assertEqual(c.check(stamp(),stamp(210,raw=-10)),200)
        for i in (0,1,2):
            c.check(stamp(i*100,boot=i*100),stamp(i*100+100,boot=i*100+100))
        with self.assertRaisesRegex(c.TimingFault,"cumulative"):
            c.check_segment(stamp(),stamp(300,boot=300))

    def test_real_suspend_with_all_guest_clocks_stopped(self):
        prev = stamp(10),[400,300]
        c.check_host(prev,(stamp(210),[610,500]))
        for counters,reason in [([5000,500],"host-suspend"),([5500,5400],"host-guest"),
                                ([30,10],"reversed"),([600],"bad-host")]:
            with self.subTest(reason=reason), self.assertRaisesRegex(c.TimingFault,reason):
                c.check_host(prev,(stamp(210),counters))

    def test_warmup_blocks_bad_host_before_dispatch(self):
        with patch.object(c.time,"sleep"), patch.object(c,"sample",side_effect=[stamp(),stamp(101)]):
            with self.assertRaisesRegex(c.TimingFault,"host-suspend"):
                c.warmup(iter([[0,0],[400,100]]).__next__)

    def test_cpu_and_full_uncapped_time(self):
        self.assertEqual(c.check_run(stamp(),stamp(10001),9990),10001)
        for raw,cpu,reason in [(10000,87879,"cpu-disagreement"),(9800,7000,"cpu-disagreement"),
                               (10251,10240,"late-reaping"),(100,float("nan"),"invalid"),
                               (0,0,"invalid"),(120,-1,"invalid")]:
            with self.subTest(raw=raw), self.assertRaisesRegex(c.TimingFault,reason):
                c.check_run(stamp(),stamp(raw),cpu)

    def test_budget_boundary_and_uncapped_observation(self):
        row = dict(sha256="x",method="spacer",cpu=0,order=0,status="TIMEOUT",exit_code=None,
                   wait_code=-9,raw_ms=10012,elapsed_ms=10000,cpu_ms=9999,peak_kib=1)
        journal.check_result(row,stamp(),stamp(10012))
        for change in (dict(raw_ms=10000),dict(elapsed_ms=9999),dict(exit_code=0),dict(status="ERROR")):
            with self.assertRaises(ValueError):
                journal.check_result({**row,**change},stamp(),stamp(10012))
        with self.assertRaises(ValueError):
            journal.check_result(row,stamp(),stamp(9999))
