"""Bounded search for finite predicate-language obstructions, not program bugs."""
import argparse
import json
import os
from pathlib import Path
import sys

import z3

from .mixed_budget import cohort
from .chc_next import stage

LIMIT = 8500
DEPTH = 32


def check(loop, bank, bits, path):
    """Re-evaluate actual transitions and each abstract bridge independently."""
    from loopinv.ice import Budget
    from loopinv.trace import _holds
    budget = Budget(15000)
    states = [tuple(s) for s in path]
    if not states or len(states)%2 or any(len(s) != len(loop.state) or
            any(type(x) is not int for x in s) or any(s[k] not in (0, 1) for k in loop.bool_slots)
            for s in states):
        raise ValueError("incomplete frames")
    if not _holds(loop.precondition, loop.state, states[0], budget):
        raise ValueError("not a fact")
    different = 0
    for i in range(0, len(states), 2):
        a, b = states[i:i+2]
        if any(a[k] != b[k] for k in bits) or bank.vector(a) != bank.vector(b):
            raise ValueError("distinguishable bridge")
        different += int(a != b)
        if i+2 < len(states) and not _holds(z3.And(loop.guard, loop.transition),
                loop.state+loop.next_state, b+states[i+2], budget):
            raise ValueError("spurious concrete edge")
    if not _holds(z3.And(loop.exit_condition, z3.Not(loop.postcondition)),
                  loop.state, states[-1], budget):
        raise ValueError("not an error target")
    if not different:
        raise ValueError("unexpected concrete error path for a safe reference")
    return different


def search(loop, bank, bits, limit=LIMIT, depth=DEPTH):
    """At every bridge, lazily add missing agreements of Boolean-valued atoms."""
    from loopinv.ice import Budget, SearchStopped
    from loopinv.synthesis import state_values
    budget = Budget(limit)
    solver = z3.Solver()
    frames = []
    complete = -1
    extra = 0
    def fresh():
        return tuple(z3.FreshInt("sig") for _ in loop.state)
    try:
        for i in range(depth+1):
            budget.remaining_ms()
            a, b = fresh(), fresh()
            if not frames:
                solver.add(z3.substitute(loop.precondition, *zip(loop.state, a)))
            else:
                solver.add(z3.substitute(z3.And(loop.guard, loop.transition),
                           *zip(loop.state+loop.next_state, frames[-1]+a)))
            solver.add(*(a[k] == b[k] for k in bits))
            for k in set(loop.bool_slots)-set(bits):
                solver.add(z3.Or(a[k] == 0, a[k] == 1), z3.Or(b[k] == 0, b[k] == 1))
            frames.extend((a, b))
            bad = z3.substitute(z3.And(loop.exit_condition, z3.Not(loop.postcondition)), *zip(loop.state, b))
            while True:
                solver.push()
                solver.add(bad)
                if budget.check(solver, "verification") == z3.unsat:
                    solver.pop()
                    complete = i
                    break
                m = solver.model()
                solver.pop()
                states = []
                missing = []
                for j in range(0, len(frames), 2):
                    budget.remaining_ms()
                    x, y = frames[j:j+2]
                    u, v = state_values(m, x), state_values(m, y)
                    states.extend((u, v))
                    for col, (p, q) in enumerate(zip(bank.vector(u), bank.vector(v), strict=True)):
                        if p == q:
                            continue
                        lo, hi = bank.axes[col//2]
                        def expr(s):
                            t = s[lo] if hi is None else s[lo]-s[hi]
                            return -t if col%2 else t
                        cut = bank.cuts[min(p, q)]
                        missing.append((expr(x) <= cut) == (expr(y) <= cut))
                        if len(missing) >= 80:
                            break
                    if len(missing) >= 80:
                        break
                if not missing:
                    bridges = check(loop, bank, bits, states)
                    return dict(stop="obstruction", depth=i, bridges=bridges,
                                path=states, queries=budget.queries["verification"], added=extra)
                extra += len(missing)
                solver.add(*missing)
        stop = "depth limit"
    except SearchStopped:
        stop = "time limit"
    return dict(stop=stop, through=complete, queries=budget.queries["verification"], added=extra)


def job(h, raw, projection, pkg):
    sys.path.insert(0, str(pkg.parent))
    from loopinv import chc, contexts
    if Path(chc.__file__).parent != pkg:
        raise ValueError("wrong source")
    p = chc.parse_chc(raw.decode())
    bank = contexts.Regions(p.loop, ())
    full = tuple(p.loop.bool_slots)
    result = dict(sha256=h, full=search(p.loop, bank, full))
    if len(projection) < len(full) and result["full"]["stop"] != "obstruction":
        result["projection"] = search(p.loop, bank, projection)
    return result


def run(folder, workers):
    from . import hull_release as release
    info, _ = cohort()
    dev = dict(stage.chc26.load_dev())
    rows = list(map(json.loads, (folder/"domain.jsonl").read_text().splitlines()))
    axes = {r["sha256"]: r["stages"][0]["bits"] for r in rows}
    if sorted(axes) != list(info):
        raise ValueError("wrong projection list")
    tasks = [(h, dev[h], axes[h]) for h in info]
    cpus = [[c] for c in sorted(os.sched_getaffinity(0))[:workers]]
    if not cpus or workers < 1:
        raise ValueError("bad workers")
    with (stage.pinned.package(commit=release.RELEASE, source_sha256=release.SOURCE_SHA) as pkg,
          (folder/"bridges.jsonl").open("x") as out):
        for record in stage.run.blocks(tasks, cpus, job, pkg):
            out.write(json.dumps(record, separators=(",", ":"))+"\n")
            out.flush()
            print(record["sha256"][:7], record["full"]["stop"], record.get("projection", {}).get("stop", ""))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("--workers", type=int, default=12)
    args = parser.parse_args()
    run(args.folder, args.workers)
