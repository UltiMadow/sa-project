import json
import os
from pathlib import Path
import selectors
import signal
import sys
import tempfile
from unittest import TestCase
from unittest.mock import patch

from evaluation import batch_clock as clock, guarded_batch as batch, guarded_journal as j
from evaluation import guarded_report as report, guarded_timer as timer
from tests.test_guarded_clock import stamp


def fake_result(job):
    h,m,k = job
    return dict(cpu=0,sha256=h,method=m,order=k,elapsed_ms=20,raw_ms=20,cpu_ms=16,
                wait_code=0,exit_code=0,peak_kib=4,status="UNKNOWN")


class BatchTests(TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)/"trial"
        self.cfg = {"kind":"pilot"}
        self.now = 10000
        self.ids = ["a"]
        p = patch.object(clock,"sample",side_effect=lambda: stamp(self.now))
        p.start()
        self.addCleanup(p.stop)

    def session(self,resume=False):
        return j.session(self.root,self.cfg,self.ids,lambda:[self.now]*2,resume)

    def do_one(self,log):
        job = log.audit.pending[0][0]
        log.record("launch",cpu=0,job=job)
        self.now += 20
        log.record("result",row=fake_result(job))
        return job

    def test_schedule_and_pilot_isolation(self):
        plan = batch.frozen.read_plan()
        meta = batch.cohort(plan,final=False)
        self.assertEqual({r["split"] for r in meta.values()},{"dev"})
        self.assertEqual(len(meta),8)
        schedule = j.queues(meta)
        self.assertEqual(list(schedule),list(range(8)))
        for i,h in enumerate(sorted(meta)):
            slots = schedule[i]
            self.assertEqual(slots[0][1],j.METHODS[i%5])
            self.assertEqual({m for _,m,_ in slots},set(j.METHODS))
            self.assertEqual([k for a,_,k in slots if a==h],list(range(5)))

    def test_checkpoint_resumes_only_missing_jobs_once(self):
        with self.session() as log:
            self.do_one(log)
            log.record("pause")
        self.now += 900000
        with self.session(True) as log:
            self.assertEqual(log.audit.count,1)
            for _ in range(4):
                self.do_one(log)
            log.record("seal")
        self.assertEqual(j.restore(self.root,self.cfg,self.ids).count,5)
        with self.assertRaisesRegex(ValueError,"SEALED"), self.session(True):
            pass
        with self.assertRaises(FileExistsError), self.session():
            pass

    def test_corruption_and_protocol_change(self):
        with self.session() as log:
            log.record("pause")
        with self.assertRaisesRegex(ValueError,"protocol"):
            j.restore(self.root,{},self.ids,"PAUSED")
        with (self.root/"journal.jsonl").open("a") as f:
            f.write(" ")
        with self.assertRaisesRegex(ValueError,"digest"), self.session(True):
            pass

    def test_no_results_from_crash_or_pause(self):
        with self.session() as log:
            with self.assertRaisesRegex(ValueError,"RUNNING"):
                j.restore(self.root,self.cfg,self.ids)
            log.record("pause")
        with patch.object(report.refs,"references") as labels, patch.object(batch,"raw_inputs") as raw:
            with self.assertRaisesRegex(ValueError,"PAUSED"):
                report.review(self.root,self.cfg,self.ids)
            labels.assert_not_called()
            raw.assert_not_called()

    def test_host_sleep_quarantines_all_active_work(self):
        with self.assertRaisesRegex(clock.TimingFault,"host-suspend"), self.session() as log:
            self.do_one(log)
            log.record("launch",cpu=0,job=log.audit.pending[0][0])
            log.probe = lambda:[20000,10030]
            self.now += 300
            log.record("heartbeat")
        state = json.loads((self.root/"state.json").read_text())
        self.assertEqual(state["phase"],"QUARANTINED")
        self.assertEqual(state["active"]["0"][1],"spacer")
        self.assertEqual(state["count"],1)
        self.assertEqual(state["attempt"]["host"],[20000,10030])
        with self.assertRaisesRegex(ValueError,"QUARANTINED"), self.session(True):
            pass
        with patch.object(report.refs,"references") as labels:
            with self.assertRaisesRegex(ValueError,"QUARANTINED"):
                report.review(self.root,self.cfg,self.ids)
            labels.assert_not_called()

    def test_isolated_wall_step_warns_but_must_have_continuous_host(self):
        with self.session() as log:
            log.record("heartbeat",now=stamp(self.now,real=-1080))
            log.record("pause")
        audit = j.restore(self.root,self.cfg,self.ids,"PAUSED")
        self.assertEqual(audit.warnings[0],(0,"realtime-step",-1080))
        with self.assertRaisesRegex(clock.TimingFault,"realtime-step"), self.session(True) as log:
            log.record("heartbeat",now=stamp(self.now,real=1550525))

    def test_no_silent_host_probe_loss(self):
        with self.assertRaisesRegex(clock.TimingFault,"missing-host"), self.session() as log:
            log.record("heartbeat",now=stamp(self.now+1001))

    def test_unfinished_and_duplicate_jobs(self):
        with self.assertRaisesRegex(ValueError,"incomplete"), self.session() as log:
            log.record("seal")
        a = j.Audit(self.ids)
        a.accept(dict(op="start",clock=stamp(),host=[0,0]))
        job = a.pending[0][0]
        a.accept(dict(op="launch",clock=stamp(),cpu=0,job=job))
        with self.assertRaisesRegex(ValueError,"live jobs"):
            a.accept(dict(op="pause",clock=stamp(10),host=[10,10]))
        row = dict(op="result",clock=stamp(20),row=fake_result(job))
        a.accept(row)
        with self.assertRaisesRegex(ValueError,"duplicate"):
            a.accept(row)

    def test_interrupt_stops_future_launches(self):
        with timer.graceful_stop() as pause, self.session() as log:
            os.kill(os.getpid(),signal.SIGINT)
            with patch.object(timer,"Job") as job:
                timer.dispatch(log,{"a":b""},{},pause)
                job.assert_not_called()
        self.assertEqual(log.audit.status,"PAUSED")

    def test_native_evidence_and_exit_code(self):
        row = dict(fake_result(("x","spacer",1)),status="PROVED",output="sat",evidence="native-answer")
        j.check_result(row,stamp(),stamp(20))
        for extra in (dict(output="unsat"),dict(wait_code=-9),dict(evidence="invalid")):
            with self.assertRaises(ValueError):
                j.check_result({**row,**extra},stamp(),stamp(20))

    def test_read_only_export(self):
        with self.session() as log:
            for _ in range(5):
                self.do_one(log)
            log.record("seal")
        outputs = {"RESULTS.md":"ok"}
        report.publish(self.root,outputs)
        report.publish(self.root,outputs)
        with self.assertRaisesRegex(ValueError,"differs"):
            report.publish(self.root,{"RESULTS.md":"bad"})

    def test_certificate_failure_stops_before_labels(self):
        with self.session() as log:
            for _ in range(5):
                self.do_one(log)
            log.record("seal")
        with patch.object(batch,"raw_inputs"), patch.object(report.refs,"references") as labels, \
                patch.object(report,"replay",side_effect=ValueError("bad proof")):
            with self.assertRaisesRegex(ValueError,"bad proof"):
                report.review(self.root,self.cfg,self.ids)
            labels.assert_not_called()
        self.assertFalse((self.root/"scores.csv").exists())

    def test_live_solver_is_reaped_on_bad_heartbeat(self):
        # Exercise the real OS process group, without starting a solver.
        cmd = ["prlimit","--core=0","--",sys.executable,"-c","import time; time.sleep(30)"]
        jobs = []
        real_job = timer.Job
        def launch(*args):
            jobs.append(real_job(*args))
            self.now += 300
            return jobs[-1]
        with self.assertRaisesRegex(clock.TimingFault,"host-suspend"), self.session() as log:
            log.probe = lambda:[self.now+2000,self.now]
            with patch.object(timer.dev,"command",return_value=cmd), patch.object(timer,"Job",launch):
                timer.dispatch(log,{"a":b""},{},[])
        self.assertEqual(len(jobs),1)
        self.assertEqual(jobs[0].proc.returncode,-signal.SIGKILL)
        self.assertFalse(Path(jobs[0].tmp).exists())

    def test_live_timeout_is_a_scored_observation(self):
        cmd = ["prlimit","--core=0","--",sys.executable,"-c","import time; time.sleep(30)"]
        with self.session() as log, selectors.DefaultSelector() as sel, \
                patch.object(timer.dev,"command",return_value=cmd), patch.object(clock,"LIMIT_MS",100):
            job = timer.Job(0,log.audit.pending[0][0],b"",{},sel,log)
            try:
                self.now += 103
                job.finish(False,log,{})
            finally:
                job.close()
            row = log.audit.data["a"][j.dev.MAIN]
            self.assertEqual((row["status"],row["raw_ms"],row["elapsed_ms"]),("TIMEOUT",103,100))
            self.assertEqual(row["wait_code"],-9)
            log.record("pause")

    def test_no_extra_queries_or_scores_for_unavailable_safe_direction(self):
        data = {"a":{m:fake_result(("a",m,i)) for i,m in enumerate(j.METHODS)}}
        info = {"a":dict(input="x",group="g",label="unsat")}
        out = report.tables("pilot",info,data,0,[])
        self.assertNotIn("ice-dt",out["intervals.csv"])
        self.assertIn("ice-dt",out["scores.csv"])

    def test_frozen_snapshot_rejects_drift(self):
        # Verify the archive comparison without assuming a future release tag exists.
        import io
        import tarfile
        tmp = io.BytesIO()
        with tarfile.open(fileobj=tmp,mode="w") as arc:
            arc.add(Path(batch.__file__),arcname="evaluation/guarded_batch.py")
        with patch.object(batch.subprocess,"check_output",side_effect=["abc",tmp.getvalue()]), \
                self.assertRaisesRegex(ValueError,"differs from frozen"):
            batch.check_tag()
