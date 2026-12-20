"""Check release selection and protocol without running any benchmark inputs."""
from copy import deepcopy
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from evaluation import chc_freeze as release


class FreezeTests(TestCase):
    def test_primary_and_development_matrix(self):
        plan = release.read_plan()
        self.assertEqual(plan["comparison"][0], "context-steady")
        self.assertEqual(len(plan["development_only"]), 8)
        self.assertTrue(set(plan["comparison"]).isdisjoint(plan["development_only"]))
        self.assertEqual(plan["cohort"]["dev"]["size"], 805)

    def test_reject_reselection_and_resource_changes(self):
        original = release.read_plan()
        for group, key, value in (("release", "method", "context-handoff"),
                                  ("budget", "cpus", list(range(16))),
                                  ("budget", "limit_ms", 20000),
                                  ("comparison", 0, "context-paced"),
                                  ("development_only", 0, "context-steady")):
            plan = deepcopy(original)
            plan[group][key] = value
            with self.assertRaises(ValueError):
                release.validate(plan)

    def test_reject_changed_partition_digest(self):
        plan = release.read_plan()
        plan["cohort"]["dev"]["sha256"] = "f" * 64
        with self.assertRaisesRegex(ValueError, "different metadata"):
            release.validate(plan)

    def test_moved_tag_never_opens_package(self):
        with patch.object(subprocess, "check_output", return_value="0" * 40), \
                patch.object(release.pinned, "package") as open_package:
            with self.assertRaises(ValueError), release.package():
                self.fail("unexpected package")
            open_package.assert_not_called()

    def test_frozen_source_supports_all_internal_methods(self):
        plan = release.read_plan()
        with release.pinned.package(commit=release.COMMIT, source_sha256=release.SOURCE) as folder:
            script = ("import sys, json; sys.path.insert(0, sys.argv[1]); "
                      "from loopinv import verify; "
                      "print(json.dumps([*verify.STRATEGIES, verify.BMC]))")
            out = subprocess.check_output([sys.executable, "-I", "-B", "-c", script, folder.parent],
                                          cwd=folder.parent, text=True)
            available = set(json.loads(out))
            self.assertTrue(set(plan["development_only"] + [release.METHOD]) <= available)
            self.assertTrue(available.isdisjoint({"context-paced", "context-handoff"}))

    def test_smoke_is_synthetic_only(self):
        with TemporaryDirectory() as tmp, patch.object(subprocess, "check_output") as run:
            run.side_effect = [json.dumps(dict(status=status, certificate="demo", evidence="test"))
                               for status in ("PROVED", "VIOLATED")]
            with patch("builtins.print"):
                release.smoke(Path(tmp) / "loopinv", release.read_plan()["budget"])
            paths = [call.args[0][-2] for call in run.call_args_list]
            self.assertEqual(paths, [release.ROOT / "benchmarks/synthetic-polynomial/inputs" /
                                     f"odd-2-shear-{s}.smt2" for s in ("safe", "bug")])
