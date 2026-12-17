"""Development-only two-bit guard sensitivity probe on observed mask conflicts."""

import argparse
import json
import sys
from concurrent.futures import ThreadPoolExecutor
from functools import partial
from itertools import combinations
from pathlib import Path


def extended(base):
    """Keep all original tiers. Only consult the extra block after they fail."""
    from loopinv.ice import Disjunction

    class TwoBit(base):
        def __init__(self, *args):
            super().__init__(*args)
            self.offset = self.levels[-1]
            self.pairs = list(combinations(range(len(self.guards)), 2))
            width = self.offset + 4*len(self.pairs)*self.block
            self.levels += (width,)
            self.stats.update(extra_columns=width-self.offset, extra_used=0)

        def reject(self, point):
            if point not in self.points:
                mask = super().reject(point)
                linear = (mask >> self.prefix) & ((1 << self.block)-1)
                for k, (i, j) in enumerate(self.pairs):
                    choice = 2*point[self.guards[i]] + point[self.guards[j]]
                    mask |= linear << (self.offset + (4*k+choice)*self.block)
                self.points[point] = mask
            return self.points[point]

        def decode(self, index):
            if index < self.offset:
                return super().decode(index)
            pair, raw = divmod(index-self.offset, self.block)
            k, flags = divmod(pair, 4)
            i, j = self.pairs[k]
            self.stats["extra_used"] += 1
            return Disjunction(super().decode(2*i + flags//2),
                               Disjunction(super().decode(2*j + flags%2), super().decode(self.prefix+raw)))

    return TwoBit


if __name__ == "__main__" and sys.argv[1:2] == ["--worker"]:
    package = Path(sys.argv[3])
    sys.path[:0] = [str(package.parent), str(Path(__file__).resolve().parent)]
    import chc_residual as run
    from loopinv import verify, guarded
    verify.OPTIONS["max_rounds"] = 512
    guarded.GuardedSearch = extended(guarded.GuardedSearch)
    run.worker("long", package, Path(sys.argv[4]), int(sys.argv[5]))
    sys.exit(0)

from . import chc_baseline as base, chc_native_gap, chc_residual as run, chc_residual_limits as limits, pinned


def conflicts(profiles):
    return {h for h, row in profiles.items() if row["attempts"] and
            row["attempts"][0].get("fallback") == "inconsistent"}


def config(root, workers):
    return dict(run.config("pairs", workers), probe_sha256=base.sha(Path(__file__)),
                helper_limits=base.sha(Path(limits.__file__)),
                profile_sha256=base.sha(root/"profile.jsonl"), rounds=512)


def measure(folder):
    gap, *_ = run.cohort()
    cfg, *rows = map(json.loads, (folder/"profile.jsonl").read_text().splitlines())
    workers = cfg["workers"]
    if cfg != run.config("profile", workers) or [r["sha256"] for r in rows] != sorted(gap):
        raise ValueError("invalid profile")
    selected = conflicts({r["sha256"]: r for r in rows})
    inputs = chc_native_gap.inputs_for({h: gap[h] for h in selected})
    with pinned.package(commit=run.COMMIT, source_sha256=run.SOURCE) as package:
        with (folder/"pairs.jsonl").open("x") as f, ThreadPoolExecutor(workers) as pool:
            print(json.dumps(config(folder, workers)), file=f, flush=True)
            for row in pool.map(partial(limits.job, package=package, mode="pairs", worker=__file__), sorted(inputs.items())):
                print(json.dumps(row, separators=(",", ":")), file=f, flush=True)
    print("Two-bit sensitivity checks", len(selected))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=run.OUT)
    measure(parser.parse_args().output)
