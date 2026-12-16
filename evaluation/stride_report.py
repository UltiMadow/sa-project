"""Verify the paired stride experiment, including every proof and trace."""

import argparse
import json
from pathlib import Path

from loopinv import stride
from . import periodic_report, piecewise_report
from .paired_report import paired_report

CONTROL, METHOD = "periodic", "stride"
FAMILIES = ("relative-rate", "switch-stride")


def check_attempt(row):
    prior = periodic_report.check_attempt(row)
    data = piecewise_report.check_attempt(row, key=METHOD, max_rounds=stride.StrideGuide.max_rounds)
    if data is None:
        return None
    phases = data["partitions"]
    segment = json.loads(row["piecewise"])
    if (len(phases) >= stride.MAX_CELLS or len(data["clauses"]) > 1
            or sum(p["generation_queries"] for p in (data, prior, segment)) > int(row["ice_queries"])
            or sum(p["proved"] for p in (data, prior, segment)) > 1):
        raise ValueError("inconsistent stride search")
    for index, edge in enumerate(phases, 1):
        if (edge["target"] != index or not 0 <= edge["source"] < index
                or not 1 <= edge["branch"] <= stride.MAX_BRANCHES
                or not edge["delta"] or not all(type(v) is int for v in edge["delta"])
                or any(r not in data["clauses"][0] for r in edge["residues"])):
            raise ValueError("invalid stride phase")
    return data


def report(root, output):
    paired_report(root, output, method=METHOD, control=CONTROL, families=FAMILIES,
                  title="步长与跨界分析", family_title="相对速率与步长切换", label="步长",
                  check_control=periodic_report.check_attempt, check_method=check_attempt)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--results", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path)
    args = parser.parse_args()
    report(args.results, args.output_dir or args.results)
