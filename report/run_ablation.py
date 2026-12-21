"""Post-evaluation ablation only. Run from the repo root with -m report.run_ablation."""
import argparse
import csv
import json
import os
from pathlib import Path

from evaluation import guarded_batch as batch, guarded_journal as journal, guarded_report
from evaluation import formal_dev as dev

DEST = dev.ROOT / "build/chc26/ablation-addendum"


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("action", choices=["run", "resume", "review"])
    cli.add_argument("--folder", type=Path, default=DEST)
    args = cli.parse_args()
    folder = args.folder.resolve()
    if not folder.is_relative_to(DEST.resolve()) or folder == DEST.resolve():
        raise ValueError("choose a new subdirectory of build/chc26/ablation-addendum")
    if os.sched_getaffinity(0) != set(dev.CPUS):
        raise ValueError("use taskset -c 0-7")
    commit = batch.check_tag()
    plan = dev.frozen.read_plan()
    meta = batch.cohort(plan, final=True)
    raw = batch.raw_inputs(meta)
    methods = tuple(plan["development_only"])
    if len(methods) != 8 or set(methods) & set(plan["comparison"]):
        raise ValueError("expected exactly the eight missing methods")
    # This standalone process has a separate matrix and journal. Leave the
    # five-method driver, its archived scores and both frozen tags intact.
    cfg = batch.protocol(plan, meta, final=True)
    cfg.update(kind="post-evaluation-ablation", methods=list(methods),
               rotation="index modulo 8", base_driver_commit=commit,
               addendum_sha256=dev.run.base.sha(Path(__file__)))
    original = journal.METHODS
    journal.METHODS = methods
    try:
        if args.action != "review":
            if args.action == "resume":
                journal.restore(folder, cfg, meta, "PAUSED")
            elif folder.exists():
                raise FileExistsError(folder)
            batch.preflight(plan)
            print("Launching", len(meta) * len(methods), "additional jobs", flush=True)
            batch.measure(folder, cfg, raw, args.action == "resume")
            if json.loads((folder / "state.json").read_text())["phase"] == "PAUSED":
                return
        audit = journal.restore(folder, cfg, meta)
        if audit.count != len(meta)*len(methods):
            raise ValueError("incomplete addendum")
        count = guarded_report.replay(audit.data, raw)
        fields = ["sha256", "method", "cpu", "order", "status", "elapsed_ms", "raw_ms",
                  "cpu_ms", "peak_kib", "evidence", "phase", "reason"]
        with (folder / "addendum.csv").open("w", newline="") as f:
            writer = csv.DictWriter(f, fieldnames=fields, extrasaction="ignore", lineterminator="\n")
            writer.writeheader()
            for h in sorted(meta):
                writer.writerows(audit.data[h].values())
        digest = {n:dev.run.base.sha(folder/n) for n in
                  ["config.json", "state.json", "journal.jsonl", "addendum.csv"]}
        review = dict(replayed=count, count=audit.count, warnings=len(audit.warnings),
                      methods=list(methods), files=digest, script=cfg["addendum_sha256"],
                      solver=plan["release"]["commit"], base_driver=commit,
                      clocks=list(guarded_report.clock_rows(folder)))
        (folder / "review.json").write_text(json.dumps(review, indent=2) + "\n")
        print("Sealed", audit.count, "observations and replayed", count, "decisions.")
    finally:
        journal.METHODS = original


if __name__ == "__main__":
    main()
