"""Verify the archived three-tool extension without launching an external process."""
import gzip
import json
from pathlib import Path
import unittest

from . import external_records as rec


class External(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        path = Path(__file__).resolve().parent / "external"
        cls.cfg = (path / "config.json").read_bytes()
        cls.state = json.loads((path / "state.json").read_bytes())
        cls.log = gzip.decompress((path / "journal.jsonl.gz").read_bytes())
        cls.slots, cls.labels = rec.baseline()
        cls.cases = rec.load(path)

    def test_schedule_and_coverage(self):
        self.assertEqual(len(self.cases), 3453)
        self.assertEqual({(r["sha256"], r["method"]) for r in self.cases},
                         {(h, m) for h in self.slots for m in rec.METHODS})
        for r in self.cases:
            h = r["sha256"]
            self.assertEqual(int(r["cpu"]), self.slots[h])
            self.assertLessEqual(float(r["elapsed_ms"]), 10000)
            self.assertEqual(r["status"], rec.scored(r["raw_status"], self.labels[h]))
        self.assertEqual({int(r["cpu"]) for r in self.cases}, set(range(8)))

    def test_partial_tampered_wrong_resources_rejected(self):
        for state, config, log in (
            (dict(self.state, phase="RUNNING"), self.cfg, self.log),
            (self.state, self.cfg, self.log[:-1]),
        ):
            with self.assertRaises(ValueError):
                rec.extract(config, state, log, self.slots, self.labels)
        cfg = json.loads(self.cfg)
        cfg["budget"]["limit_ms"] += 1
        changed = json.dumps(cfg).encode()
        with self.assertRaisesRegex(ValueError, "wrong budget"):
            rec.extract(changed, dict(self.state, config=rec.digest(changed)),
                        self.log, self.slots, self.labels)

    def test_portfolio_must_enable_all_four_engines_and_validation(self):
        cfg = json.loads(self.cfg)
        for idx, bad in ((7, "--version"), (8, "spacer"), (9, "--no-validate")):
            edited = json.loads(self.cfg)
            edited["commands"]["golem-portfolio"][idx] = bad
            with self.assertRaisesRegex(ValueError, "unrecognized command"):
                rec.verify_commands(edited)
        rec.verify_commands(cfg)

    def test_first_launch_must_follow_pinned_queue(self):
        lines = self.log.splitlines()
        for i, line in enumerate(lines):
            event = json.loads(line)
            if event["op"] == "launch":
                event["cpu"] ^= 1
                lines[i] = json.dumps(event).encode()
                break
        changed = b"\n".join(lines) + b"\n"
        with self.assertRaisesRegex(ValueError, "invalid CPU schedule"):
            rec.extract(self.cfg, dict(self.state, journal=rec.digest(changed)),
                        changed, self.slots, self.labels)

    def test_only_loat_may_poll(self):
        self.assertEqual(json.loads(self.cfg)["polling_exception"], ["loat"])
        audit = [r for r in self.cases if float(r["raw_ms"])-float(r["cpu_ms"]) >= 1000]
        self.assertTrue(all(r["method"] == "loat" for r in audit))
        for cpu in range(8):
            slot = [r for r in self.cases if int(r["cpu"]) == cpu]
            self.assertTrue(slot)
            busy = sum(float(r["cpu_ms"]) for r in slot)
            total = sum(float(r["raw_ms"]) for r in slot)
            self.assertGreater(busy / total, .8)

    def test_strict_answers(self):
        base = dict(status="VIOLATED", output="unsat", exit_code=0, oom_kills=0,
                    evidence="native-answer", method="mucyc")
        rec.verify_decision(base)
        for patch in [dict(method="golem-portfolio"), dict(output="unsat\nsat"), dict(oom_kills=1),
                      dict(method="loat", winner="kind", output="unsat\nunknown\nsolved by kind"),
                      dict(exit_code=1)]:
            with self.assertRaises(ValueError):
                rec.verify_decision(dict(base, **patch))
        rec.verify_decision(dict(base, method="golem-portfolio", evidence="golem-validated",
                                 output="unsat\nInternal witness validation successful!"))
        rec.verify_decision(dict(base, method="loat", winner="kind", output="unsat\nsolved by kind"))

    def test_conflicting_and_unrated_labels_get_no_credit(self):
        self.assertEqual(rec.scored("PROVED", "unsat"), "CONFLICT")
        self.assertEqual(rec.scored("VIOLATED", "sat_validated"), "CONFLICT")
        self.assertEqual(rec.scored("VIOLATED", "placeholder"), "UNRATED")
        self.assertEqual(rec.scored("PROVED", "expected_true"), "UNRATED")
        self.assertEqual(rec.scored("PROVED", "sat"), "PROVED")
        self.assertEqual(rec.scored("TIMEOUT", "unsat"), "TIMEOUT")


if __name__ == "__main__":
    unittest.main()