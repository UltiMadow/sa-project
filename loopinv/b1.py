"""Evaluate the frozen B1 splits. Reserved inputs require an explicit final run."""

from __future__ import annotations

import argparse
import subprocess
import sys
from pathlib import Path

from .suites import DEV, FINAL, ROOT


def selected_splits(group: str) -> tuple[str, ...]:
    if group == "dev":
        return DEV
    if group == "final":
        return FINAL
    if group in DEV:
        return (group,)
    raise ValueError(f"unknown benchmark group {group}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("group", choices=(*DEV, "dev", "final"))
    parser.add_argument("--output-dir", type=Path, default=Path("build/b1"))
    parser.add_argument("--repeat", type=int, default=1)
    args = parser.parse_args()
    if args.repeat < 1:
        parser.error("--repeat must be positive")
    for trial in range(1, args.repeat + 1):
        output = args.output_dir if args.repeat == 1 else args.output_dir / f"trial-{trial}"
        for split in selected_splits(args.group):
            print(f"Trial {trial} / {split}", flush=True)
            # Isolate the solver's process-global state between splits and trials.
            subprocess.run([sys.executable, "-m", "loopinv.spacer_benchmark",
                            "--manifest", str(ROOT / f"{split}.json"),
                            "--output-dir", str(output / split), "--max-rounds", "128",
                            "--timeout-ms", "10000", "--max-disjunctions", "3",
                            "--independent-constants"], check=True)


if __name__ == "__main__":
    main()
