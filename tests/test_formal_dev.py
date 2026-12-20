"""No held-back inputs are needed for any runner checks."""
import json
from pathlib import Path
import tempfile
from unittest import TestCase
from unittest.mock import patch

from evaluation import formal_dev as dev


def sample(h="a", m="spacer", cpu=0, pos=0):
    return dict(sha256=h, method=m, cpu=cpu, order=pos, status="PROVED", evidence="native-answer",
                elapsed_ms=100, cpu_ms=55, peak_kib=1000, exit_code=0)


class FormalRunnerTests(TestCase):
    def test_round_robin_matrices(self):
        keys = [str(i) for i in range(805)]
        main = dev.schedule(keys, 0)
        self.assertEqual(sum(map(len, main.values())), 10465)
        self.assertEqual(set(m[0] for m in list(main.values())[:13]), set(dev.METHODS))
        for index in (1, 2):
            repeat = dev.schedule(keys[:43], index)
            self.assertEqual(repeat["0"][0], dev.INTERNAL[index])
            self.assertEqual(len(repeat["0"]), 8)
            self.assertNotIn(dev.BMC, repeat["0"])
        with self.assertRaises(ValueError):
            dev.schedule(["x", "x"], 0)

    def test_parse_error_timeouts_and_native_validation(self):
        for name, out, code, expected in [
            ("spacer", b"", 0, "ERROR"), ("spacer", b"sat\nunsat", 0, "ERROR"),
            ("spacer", b"sat", 1, "ERROR"), ("spacer", b"unsat", None, "TIMEOUT"),
            ("spacer", b"unknown", 0, "UNKNOWN"), ("spacer", b"sat", 0, "PROVED"),
            ("golem-spacer", b"sat", 0, "ERROR"),
            ("golem-spacer", b"unsat\nInternal witness validation successful!", 0, "VIOLATED"),
            (dev.MAIN, b"not json", 0, "ERROR")]:
            self.assertEqual(dev.parse(name,out,b"",code,"/tmp")["status"], expected)

    def test_limits_and_certificates(self):
        for changes in [dict(elapsed_ms=10001), dict(cpu=8), dict(cpu_ms=-1),
                        dict(exit_code=None), dict(evidence=""), dict(method=dev.MAIN),
                        dict(method=dev.BMC, certificate="bad")]:
            with self.assertRaises(ValueError):
                dev.validate_row({**sample(), **changes}, 0)
        methods = {dev.MAIN:Path("/tmp/solver/loopinv"), dev.run.E5:Path("/tmp/dt/loopinv")}
        for m in dev.METHODS:
            cmd = dev.command(m,methods,Path("/tmp/input.smt2"))
            self.assertEqual(cmd[:4], ["prlimit","--core=0","--as=1073741824","--"])
            if m in dev.INTERNAL:
                self.assertIn(methods[dev.MAIN],cmd)
                self.assertIn(m,cmd)
        with self.assertRaises(ValueError):
            dev.command("context-handoff",methods,Path("input.smt2"))

    def test_journal_incomplete_duplicate_cross_cpu(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            order = {"a":["spacer","eldarica"]}
            first = json.dumps(sample()) + "\n"
            second = json.dumps(sample(m="eldarica",pos=1)) + "\n"
            f = folder/"cpu0.jsonl"
            f.write_text(first)
            self.assertEqual(list(dev.read(folder,order,partial=True)["a"]),["spacer"])
            with self.assertRaises(ValueError):
                dev.read(folder, order)
            for invalid in (first + first, second, first + second.rstrip()):
                f.write_text(invalid)
                with self.assertRaises(ValueError):
                    dev.read(folder,order,partial=True)
            f.write_text(first+second)
            self.assertEqual(len(dev.read(folder,order)["a"]),2)
            f.write_text(first)
            (folder/"cpu1.jsonl").write_text(json.dumps(sample(m="eldarica",pos=1,cpu=1))+"\n")
            with self.assertRaises(ValueError):
                dev.read(folder,order)

    def test_resume_retains_completed_methods_even_timeouts(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            plan = dev.frozen.read_plan()
            order = dev.schedule(["a"],0)["a"]
            cfg = dict(dev.protocol(plan, ["a"],0),host=dev.host())
            (folder/"config.json").write_text(json.dumps(cfg))
            first = dict(sample(m=order[0],cpu=5),status="TIMEOUT",exit_code=None,elapsed_ms=10000)
            journal = folder/"cpu5.jsonl"
            journal.write_text(json.dumps(first)+"\n")
            def recover(tasks, cpus, fn, pkgs):
                self.assertEqual(cpus,[[5]])
                self.assertEqual(tasks[0][3],1)
                with journal.open("a") as f:
                    for k, method in enumerate(order[1:],1):
                        r = dict(sample(m=method,cpu=5,pos=k),status="UNKNOWN")
                        f.write(json.dumps(r)+"\n")
                yield {}
            def run():
                return dev.measure(folder,{"a":b"demo"},["a"],0,{},plan,True)
            with patch.object(dev.run,"blocks",side_effect=recover) as pool, patch("builtins.print"):
                self.assertEqual(run()["a"][order[0]],first)
                self.assertEqual(run()["a"][order[0]],first)
                self.assertEqual(pool.call_count,1)
                cfg["driver"]="bad"
                (folder/"config.json").write_text(json.dumps(cfg))
                with self.assertRaises(ValueError):
                    run()

    def test_stability_panel_excludes_differences_due_only_to_baselines(self):
        fixed, previous = dev.previous()
        self.assertEqual((len(fixed),len(previous)),(40,43))
        data = {h:{m:sample(m=m) for m in dev.METHODS} for h in previous | {"x","y"}}
        data["x"]["spacer"]["status"] = "TIMEOUT"
        data["y"][dev.MAIN]["status"] = "TIMEOUT"
        self.assertEqual(set(dev.panel(data)),previous|{"y"})
