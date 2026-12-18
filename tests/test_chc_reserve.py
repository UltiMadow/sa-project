"""Interleaved comparison, fixed historical targets and paired repetition checks."""

from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from evaluation import chc_reserve as run, chc_reserve_report as report
from evaluation.chc_reserve import C, D, E


class ScheduleTests(TestCase):
    def test_all_methods_rotate_within_each_program(self):
        inputs = [(h,b"") for h in "abcd"]
        jobs = list(run.schedule(inputs))
        self.assertEqual([m for _,_,m in jobs],[C,D,E, D,E,C, E,C,D, C,D,E])
        self.assertEqual([h for h,_,_ in jobs],list("aaabbbcccddd"))

    def test_resume_requires_exact_prefix(self):
        with TemporaryDirectory() as folder:
            path = Path(folder)/"runs.csv"
            jobs = list(run.schedule([("a",b""),("b",b"")]))
            def check(rows):
                path.write_text(run.old.csv_text(run.bench.FIELDS,rows))
                return run.completed(path,jobs)
            a = dict(sha256="a",method=C,status="TIMEOUT")
            b = dict(a,method=D)
            self.assertEqual(check([a,b]),2)
            for rows in ([a,a],[b,a],[dict(a,status="broken")],[dict(a,sha256="b")]):
                with self.assertRaisesRegex(ValueError,"partial"):
                    check(rows)


class ReportTests(TestCase):
    def test_goals_use_the_completed_historical_repeat(self):
        yes,no,bug = (dict(status=s) for s in ("PROVED","TIMEOUT","VIOLATED"))
        history = {
            C:dict(p=no,q=yes,r=bug,s=no,t=no),
            D:dict(p=no,q=no,r=no,s=yes,t=no),
            report.reference.REPEAT:dict(p=yes,q=no,r=no,s=no,t=bug)
        }
        self.assertEqual(report.cohorts(history),({"p"},{"q","r"}))

    def test_repeats_include_changes_in_both_directions_and_archival_drift(self):
        x,y = dict(status="TIMEOUT"),dict(status="PROVED")
        data = {m:dict(a=x,b=x,c=x,d=y,e=y,f=x) for m in report.ALL}
        data[report.ARCH]["a"] = y
        data[D]["b"] = y
        data[E]["c"] = y
        self.assertEqual(report.affected(data,{"d"},{"f"}),set("abcdf"))
        with self.assertRaisesRegex(ValueError,"incomplete"):
            report.validate(data,{"d"},{"f"},[])

    def test_rejects_unexpected_extensions_and_missing_methods(self):
        data = {m:{"x":dict(status="TIMEOUT")} for m in report.ALL}
        gains,losses = {"x"},set()
        row = dict.fromkeys(report.prior.EXTRA,"")
        row.update(sha256="x",status="TIMEOUT",elapsed_ms="10000",reason="wall time limit")
        rows = [dict(row,method=m,trial=str(i+1)) for m in run.METHODS for i in range(report.TRIALS)]
        report.validate(data,gains,losses,rows)
        for method,key,val,msg in ((E,"pair_extra","1","ordinary"),(E,"location_grant_ms","1600","reserve"),
                                   (C,"context_extra","1","unexpected C")):
            i = next(i for i,r in enumerate(rows) if r["method"]==method)
            changed = rows.copy()
            changed[i] = dict(rows[i],**{key:val})
            with self.assertRaisesRegex(ValueError,msg):
                report.validate(data,gains,losses,changed)
        with self.assertRaises(ValueError):
            report.validate(data,gains,losses,rows[:-1]+[rows[0]])

    def test_repeat_changes_only_order_and_runner(self):
        from evaluation.chc_reserve_repeat import settings
        one = dict(order="rotate-by-input",runner_sha256="main",solver_sha256="E",
                   workers=12,timeout_ms=10000)
        two = settings(one)
        self.assertEqual({k for k in one if one[k]!=two[k]},{"order","runner_sha256"})
        self.assertEqual(two["order"],"ascending-sha256")

    def test_repeat_compares_the_entire_environment_before_timing(self):
        import json
        from evaluation import chc_reserve_repeat as runner

        with TemporaryDirectory() as folder:
            root = Path(folder)
            (root/"settings.json").write_text(json.dumps({E:{"workers":1}}))
            with patch.object(runner.chc26,"load_dev",return_value=[(i,b"") for i in range(805)]), \
                    patch.object(runner.bench,"snapshot"), \
                    patch.object(run.chc_portfolio,"settings",return_value={}), \
                    patch.object(runner.bench,"evaluate") as evaluate:
                with self.assertRaisesRegex(ValueError,"environment"):
                    runner.repeat(root/"out",root)
                evaluate.assert_not_called()

    def test_repeat_archive(self):
        report.repeat(run.ARCHIVE)

    def test_archive(self):
        report.audit(run.ARCHIVE)
