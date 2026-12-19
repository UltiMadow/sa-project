"""Check archived HOLA/31 witnesses on the next recorded candidate, without search."""

import gzip
import json
from collections import Counter
from pathlib import Path

import z3

from evaluation.chc_query_study import ARMS, decode


def holds(candidate, variables, state):
    location, values = state
    assignment = tuple(zip(variables, map(z3.IntVal, values), strict=True))
    value = z3.simplify(z3.substitute(candidate[location], *assignment))
    if not (z3.is_true(value) or z3.is_false(value)):
        raise ValueError("not a ground truth value")
    return z3.is_true(value)


def refutes(inv, variables, sample):
    src, dst = sample
    return ((src is None or holds(inv, variables, src))
            and (dst is None or not holds(inv, variables, dst)))


def inspect(trace):
    steps = list(decode(trace))
    cases = Counter()
    different = 0
    for i, ((graph, inv, failed), row) in enumerate(zip(steps, trace["rows"], strict=True)):
        samples = dict(zip(ARMS, row["witnesses"], strict=True))
        a, b = samples["fresh"], samples["cached"]
        if failed is None or not all(refutes(inv, graph.x, s) for s in (a, b)):
            raise ValueError("expected two valid counterexamples")
        if i + 1 == len(steps):
            continue
        later = steps[i + 1][1]
        different += a != b
        cases[refutes(later, graph.x, a), refutes(later, graph.x, b)] += 1
    print(trace["profile"], sum(cases.values()), "pairs,", different, "different models")
    print("Refute next: neither, fresh only, cached only, both",
          [cases[k] for k in ((False, False), (True, False), (False, True), (True, True))])


if __name__ == "__main__":
    path = Path(__file__).resolve().parents[2] / "benchmarks/chc26/queries/history.json.gz"
    with gzip.open(path, "rt", encoding="utf-8") as stream:
        for archive in json.load(stream):
            inspect(archive)
