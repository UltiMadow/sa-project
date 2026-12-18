"""Lossless comparisons of recorded event sequences, excluding timing fields."""

from collections import Counter
from hashlib import sha256
import json


def fp(data):
    return sha256(json.dumps(data, separators=(",", ":")).encode()).hexdigest()[:16]


def events(row):
    return {e["stage"]: e for e in row.get("events", ())}


def history(row):
    return [entry for e in row.get("events", ()) if e["stage"] == "ice"
            for entry in e["history"]]


def steps(row):
    # Exclude the affine warm-up and the remaining time field from comparisons.
    d = events(row)
    stage = d.get("contexts", d.get("locations", {}))
    seq = [step[:-1] for step in stage.get("steps", ()) if step[0] != "affine"]
    # Graph.certificate may also call violation on the restored, full graph.
    return seq[:stage.get("stats", {}).get("mask_rounds", len(seq))]


def first_diff(xs, ys):
    for i, (x, y) in enumerate(zip(xs, ys), 1):
        if x != y:
            return i, "changed"
    if len(xs) != len(ys):
        return min(len(xs), len(ys))+1, "shorter"
    return "", "equal"


def diff(row1, row2):
    a, b = steps(row1), steps(row2)
    i, kind = first_diff(a,b)
    j, ice = first_diff(history(row1), history(row2))
    out = dict(ice_at=j, ice_diff=ice, stage_at=i, stage_diff=kind,
               same_candidate="", sample1="", sample2="")
    if kind == "changed":
        left, right = a[i-1], b[i-1]
        out.update(same_candidate=int(left[:-1] == right[:-1]),
                   sample1=json.dumps(left[-1]), sample2=json.dumps(right[-1]))
    return out


def stop_kind(row):
    d = events(row)
    if row["status"] in ("PROVED","VIOLATED"):
        return row["status"]
    if "contexts" in d:
        s = d["contexts"]["stats"]
        if s["stop"] == "unsafe abstraction":
            return "unsafe-abstraction"
        if s["stop"] == "negative included":
            return "negative-seed"
        if s["stop"] == "Boolean region limit":
            return "region-cap"
        if s.get("rounds") == 384 and s["stop"] == "round limit":
            return "round-cap"
        if s["stop"] == "round limit":
            return "progress-stop"
        if "time" in s["stop"]:
            return "context-time"
        return "context-other"
    if "locations" in d:
        s = d["locations"]["stats"]
        if s.get("mask_samples") == 384 and s["stop"] == "no hypothesis":
            return "round-cap"
        if ("certificate" in d and (not s.get("mask_rounds") or
                                   s["mask_rounds"] > s["mask_samples"])):
            return "certificate-attempted"
        if s["stop"] == "no hypothesis":
            if s["mask_samples"] < s["mask_rounds"]:
                return "no-selection"
            if d.get("budget",{}).get("more") is False:
                return "progress-stop"
            return "no-hypothesis"
        if s["stop"] == "local disjunction cache limit":
            return "cache-limit"
        if "time" in s["stop"] or "canceled" in s["stop"]:
            return "location-time"
        return "location-other"
    return "other"


def metrics(row):
    d = events(row)
    ice = [e for e in row.get("events", ()) if e["stage"] == "ice"]
    loc = d.get("locations",{}).get("stats",{})
    ctx = d.get("contexts",{}).get("stats",{})
    stage = ctx or loc
    budget = d.get("budget",{})
    fallback = d.get("fallback",{})
    return dict(status=row["status"], wall_ms=row["elapsed_ms"], import_ms=row.get("import_ms",""),
                ice_passes=len(ice) if ice else "", ice_rounds=sum(e["rounds"] for e in ice) if ice else "",
                ice_queries=sum(e["queries"] for e in ice) if ice else "",
                early_completed=ice[0]["early"]["completed"] if ice and ice[0].get("early") else "",
                initial_stop=ice[-1]["stop"] if ice else "",
                backward_rounds=loc.get("backward_rounds",""), backward_stop=loc.get("backward_stop",""),
                cutpoints=loc.get("cutpoints",""), columns=loc.get("mask_columns",""),
                mask_rounds=loc.get("mask_rounds",""), mask_samples=loc.get("mask_samples",""),
                local_or_from=d.get("switch",{}).get("round",""), local_rounds=loc.get("local_rounds",""),
                local_rows=loc.get("local_rows",""), certificate_left=d.get("certificate",{}).get("left",""),
                ranked_rounds=d.get("ranked",{}).get("stats",{}).get("rounds",""),
                context_rounds=ctx.get("rounds",""), regions=ctx.get("regions",""),
                stage_stop=stage.get("stop",""), stage_ms=stage.get("elapsed_ms",""),
                grant_ms=stage.get("grant_ms",""), stage_end_ms=d.get("contexts",d.get("locations",{})).get("ms",""),
                stage_end_cpu=d.get("contexts",d.get("locations",{})).get("cpu",""),
                last_denial_left=budget.get("left","") if budget.get("more") is False else "",
                certificate_ms=round(d["locations"]["ms"]-d["certificate"]["ms"],2)
                if "locations" in d and "certificate" in d and
                (not loc.get("mask_rounds") or loc["mask_rounds"] > loc["mask_samples"]) else "",
                fallback_left=fallback.get("left",""), category=stop_kind(row) if d else "")


def trajectory(row):
    d = events(row)
    seq = steps(row)
    hist = history(row)
    counts = Counter(e[0] for e in hist)
    aff = [s[2] for s in d.get("locations",{}).get("steps",[]) if s[0] == "affine"]
    return dict(history_fp=fp(hist) if hist else "", positive=counts["initialization"],
                negative=counts["exit"], implication=counts["preservation"],
                reduced_edges_fp=fp(d["backward"]["edges"]) if "backward" in d else "",
                affine_fp=fp(aff) if aff else "",
                seed_fp=fp(d["seed"]["levels"]) if "seed" in d else "",
                path_fp=fp(seq) if seq else "", completed_steps=len(seq),
                continue_left=d.get("continue",{}).get("left",""))
