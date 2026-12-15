"""Check measurement provenance, equivalences, exported proofs and error traces."""

from __future__ import annotations

import ast
import csv
import json
import math
from collections import Counter, defaultdict

from loopinv import golem, lam4inv, m41, m63_report
from loopinv.benchmark import read_manifest
from loopinv.challenge import verify_proof
from loopinv.model import parse_loop
from loopinv.shear import InverseSubstitution

from . import frozen
from .catalog import DATASETS, METHODS


def overlaps():
    """Use the existing B2 equivalence criterion, keeping all frozen inputs."""
    dev, index = defaultdict(list), lam4inv.Index()
    collisions, duplicates = [], {}
    for split, path in m41.MANIFESTS.items():
        for item in read_manifest(path)[1]:
            loop = parse_loop(item["spec"])
            keys = lam4inv.signatures(loop)
            dev[tuple(sorted(keys))].append((split, item["name"], loop, keys))
    for split, case in frozen.cases():
        loop = parse_loop(case["spec"])
        keys = lam4inv.signatures(loop)
        for source, name, prior, prior_keys in dev[tuple(sorted(keys))]:
            mapping = lam4inv.renaming(loop, keys, prior, prior_keys)
            if mapping is not None:
                collisions.append(dict(dataset=DATASETS[split], case=case["name"], development=DATASETS[source],
                                       duplicate_of=name, renaming=mapping))
        hit = index.add(case["name"], loop)
        if hit:
            duplicates[case["name"]] = hit
    return dict(development_matches=collisions, within_test=duplicates)


def load(directory, checks, time_only=False):
    config = json.loads((directory / "config.json").read_text(encoding="utf-8"))
    expected = frozen.settings(time_only)
    eq = directory / "equivalence.json"
    table = directory / "results.csv"
    if (any(config[k] != v for k, v in expected.items()) or config["workers"] < 1
            or config["csv_sha256"] != m41.digest(table)
            or config["equivalence_sha256"] != m41.digest(eq)
            or json.loads(eq.read_text(encoding="utf-8")) != checks):
        raise ValueError("configuration, CSV or equivalence record mismatch")
    csv.field_size_limit(16 * 1024 * 1024)
    with table.open(encoding="utf-8", newline="") as file:
        records = list(csv.DictReader(file))
    rows = {(r["split"], r["case"], r["coefficient"], r["profile"]): r for r in records}
    if len(rows) != len(records):
        raise ValueError("duplicate measurement")
    return rows, config


def validate(loop, row, counts, time_only=False):
    method, status, proof = row["profile"], row["status"], row["invariant"]
    elapsed = float(row["elapsed_ms"])
    if (status not in ("PROVED", "UNKNOWN", "VIOLATED", "ERROR") or not row["reason"]
            or row["expected"] != "unclassified" or not math.isfinite(elapsed) or elapsed < 0
            or (status in ("PROVED", "VIOLATED") and elapsed > frozen.TIMEOUT_MS)
            or (status == "VIOLATED" and method not in ("spacer", "golem"))
            or bool(proof) != (status == "PROVED" and method != "spacer")):
        raise ValueError("inconsistent decision, budget or proof")
    extra = json.loads(row["details"])
    if not isinstance(extra, dict) or set(extra) & set(row):
        raise ValueError("invalid diagnostic fields")
    if method == "M6.3":
        m63_report.validate(loop, {**row, **extra}, counts)
    elif method == "ice-dt":
        rounds = int(row["rounds"])
        if (rounds < 1 or int(row["queries"]) < 0 or (not time_only and rounds > frozen.ROUNDS)
                or ("round budget" in row["reason"] and (time_only or rounds != frozen.ROUNDS))):
            raise ValueError("invalid ICE-DT budget")
    elif row["queries"] or row["rounds"]:
        raise ValueError("unexpected CHC learner counters")
    if proof:
        formula = golem.read_model(loop, proof) if method == "golem" else proof
        counts["verification_queries"] += len(verify_proof(loop, formula))
        counts[METHODS[method] + "_certificates"] += 1


def transport(case, coefficient, original):
    """Map a verified original proof offline. Never send it to a timed learner."""
    s, x = case["new_name"], case["source"]
    inverse = ast.parse(f"{s} - ({int(coefficient)}) * {x}", mode="eval").body
    node = InverseSubstitution(case["target"], inverse).visit(ast.parse(original, mode="eval").body)
    return ast.unparse(node)


def reference(item, loop, group, cases, originals):
    key = item.split, item.name
    result = dict(dataset=DATASETS[item.split], case=item.name, coefficient=item.coefficient)
    statuses = {r["status"] for r in group.values()}
    if {"VIOLATED", "PROVED"} <= statuses:
        raise ValueError("conflicting safety decisions")
    for method in ("M6.3", "golem", "ice-dt"):
        if group[method]["status"] == "PROVED":
            return dict(result, verdict="safe", evidence=METHODS[method])
    if item.coefficient and originals[key]["M6.3"]["status"] == "PROVED":
        proof = transport(cases[key], item.coefficient, originals[key]["M6.3"]["invariant"])
        checks = verify_proof(loop, proof)
        if "VIOLATED" in statuses:
            raise ValueError("violation contradicts transported proof")
        return dict(result, verdict="safe", evidence="offline transfer", invariant=proof, checks=checks)
    trace = m63_report.short_error(loop)
    if trace:
        if "PROVED" in statuses:
            raise ValueError("error trace contradicts a proof")
        return dict(result, verdict="unsafe", evidence="replayed error", trace=trace)
    return dict(result, verdict="unresolved", evidence="none")


def audit(directory, time_only=False, main=None):
    items, checks = frozen.inputs()
    rows, config = load(directory, checks, time_only)
    counts, table, originals, labels = Counter(), {}, {}, []
    cases = {(s, c["name"]): c for s, c in frozen.cases()}
    for item in items:
        loop = parse_loop(item.spec)
        key = item.split, item.name, item.coefficient
        group = {}
        for name in config["profiles"]:
            row = rows.pop((*key, name), None)
            if row is None:
                raise ValueError(f"missing {key}, {name}")
            validate(loop, row, counts, time_only)
            group[name] = row
        table[key] = group
        if time_only:
            if main[key]["verdict"] == "unsafe" and group["ice-dt"]["status"] == "PROVED":
                raise ValueError("supplement contradicts a replayed error")
            continue
        if not item.coefficient:
            originals[key[:2]] = group
        label = reference(item, loop, group, cases, originals)
        labels.append(label)
        if item.coefficient and label["verdict"] != table[key[:2] + ("",)]["verdict"]:
            raise ValueError("family label conflict")
        group["verdict"] = label["verdict"]
    if rows:
        raise ValueError("unexpected extra measurements")
    report = dict(commit=config["commit"], csv_sha256=config["csv_sha256"], workers=config["workers"],
                  python=config["python"], z3=config["z3"], timeout_ms=config["timeout_ms"],
                  inputs=len(items), runs=len(items)*len(config["profiles"]), rewrites=len(checks),
                  equivalence_queries=sum(len(c["checks"]) for c in checks), checks=dict(counts),
                  outcomes={METHODS[p]: dict(Counter(g[p]["status"] for g in table.values()))
                            for p in config["profiles"]})
    if not time_only:
        report["evidence"] = dict(Counter(r["evidence"] for r in labels))
        report["reference"] = labels
        report["overlap"] = overlaps()
    return table, report
