"""Audit quadratic trajectories and separate them from linear feedback proofs."""

import argparse
import json
from pathlib import Path

from loopinv import quadratic
from . import piecewise_report, stride_report
from .paired_report import paired_report

KINDS = {"quadratic": "二次轨迹", "affine": "分段线性轨迹", "feedback": "反馈边界"}


def check_attempt(row):
    prior = stride_report.check_attempt(row)
    data = piecewise_report.check_attempt(row, key="quadratic", max_rounds=quadratic.MAX_ROUNDS)
    if data is None:
        return None
    guides = [json.loads(row["piecewise"]), json.loads(row["periodic"]), prior, data]
    parts = data["partitions"]
    if (sum(g["generation_queries"] for g in guides) > int(row["ice_queries"])
            or sum(g["proved"] for g in guides) > 1 or len(parts) > 1):
        raise ValueError("inconsistent guide accounting")
    if parts:
        kind = parts[0]["kind"]
        phases = parts[0].get("phases", [])
        squares = any("**2" in clause for clause in data["clauses"])
        if (kind not in KINDS or squares != (kind == "quadratic")
                or bool(phases) != (kind != "feedback") or len(phases) > quadratic.MAX_PHASES
                or phases and (len(data["clauses"]) != 1 or any(p["degree"] == 2 for p in phases) != squares)):
            raise ValueError("incorrect proof type")
        for i, p in enumerate(phases):
            n = p["length"]
            if (n is None and i+1 != len(phases) or n is not None and (type(n) is not int or n <= 0)
                    or p["degree"] not in (0, 1, 2) or (n == 1) != (p["degree"] == 0)
                    or not 0 <= p["branch"] <= quadratic.MAX_BRANCHES
                    or bool(p["clock"]) != bool(p["degree"])):
                raise ValueError("invalid trajectory")
            if i+1 < len(phases):
                end = quadratic._at(p["start"], p["delta"], p["drift"], n)
                if list(end) != phases[i+1]["start"]:
                    raise ValueError("disconnected trajectory")
    return data


def report(root, output):
    paired_report(root, output, method="quadratic", control="stride", families=("accumulator", "feedback"),
                  title="二次轨迹与反馈边界", family_title="累加器与反馈更新", label="耦合更新",
                  check_control=stride_report.check_attempt, check_method=check_attempt, kinds=KINDS)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--results", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path)
    args = parser.parse_args()
    report(args.results, args.output_dir or args.results)
