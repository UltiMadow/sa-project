"""Interpret E5 diagnostic events from the fixed CHC development cohort."""

from itertools import combinations


def collision(row):
    """Find exact separators for the observed points. No inductiveness claims."""
    bad, points = row["bad"], row["points"]
    dims = set(range(len(bad)))
    bits, used = set(row["boolean"]), set(row["chosen"])
    active = {i for i,j in row["axes"] if j is None}
    cuts = row["cuts"]
    if not points or not used <= bits <= dims or not active <= dims-bits:
        raise ValueError("invalid region dimensions")
    if any(len(p) != len(bad) or any(p[b] != bad[b] for b in used) for p in points):
        raise ValueError("region support mismatch")

    def diff(p, i, j):
        return p[i] - (p[j] if j is not None else 0)

    def separator(subset, numeric):
        for i,j in combinations([*sorted(numeric), None], 2):
            for sign in (1, -1):
                bound = max(sign * diff(p, i, j) for p in subset)
                value = sign * diff(bad, i, j)
                if value <= bound:
                    continue
                present = i in active and (j is None or j in active)
                if present and subset is points and any(bound <= c < value for c in cuts):
                    raise ValueError("bad point already excluded by active threshold")
                name = f"x{i}" if j is None else f"(x{i}-x{j})"
                yield ("threshold" if present else "axis"), ("-" if sign < 0 else "")+name+f"<={bound}"

    def separating_rule():
        if bad in points:
            return "same-point", ""
        for i in sorted(bits-used):
            if all(p[i] != bad[i] for p in points):
                return "bit", f"b{i}!={bad[i]}"
        for axes in (active, dims-bits):
            found = next(separator(points, axes), None)
            if found:
                return found
        for i in sorted(bits-used):
            subset = [p for p in points if p[i] == bad[i]]
            if len(subset) < len(points):
                found = next(separator(subset, dims-bits), None)
                if found:
                    return "split", f"b{i}={bad[i]} => {found[1]}"
        return "unseparated", ""

    kind, example = separating_rule()
    return dict(points=len(points), omitted_bits=len(bits-used),
                omitted_axes=len(dims-bits-active), separation=kind, example=example)


def event(row, name):
    return next((e for e in row["events"] if e["event"] == name), {})


def classify(row, shape):
    if row["status"] == "PROVED":
        return "reproved"
    if row["status"] == "VIOLATED":
        return "refuted"
    branch = "location" if shape == "multi" else "pairs"
    section = event(row, branch)
    if not section:
        return "incomplete"
    stats = section["stats"]
    stop = stats["stop"]
    why = stats.get("refinement_stop", "")
    if branch == "location" and event(row, "certificate-error") and stop != "proved":
        if event(row, "certificate-error")["cause"] == stop:
            return "certificate"
    if stop == "proved":
        return "final-check"
    if "limit" in stop and "round" not in stop:
        return "limit"
    if why == "round cap":
        return "rounds"
    if "time" in stop or "time" in why or "canceled" in stop:
        return "time"
    if section["last"] in ("choice", "conflict"):
        return section["last"]
    if why in ("repeated witnesses", "repeated candidates"):
        return "repetition"
    if stop in ("no hypothesis", "no hypothesis or round limit"):
        return "stop"
    return "other"


def describe(row, info):
    loc = event(row, "location")
    pair = event(row, "pairs")
    ls, ps = loc.get("stats", {}), pair.get("stats", {})
    ctx = event(row, "context").get("stats", {})
    first = event(row, "ice")
    costs = event(row, "cost").get("times", {})
    shape = event(row, "loaded")
    tail = event(row, "tail")
    hit = event(row, "collision")
    probe = collision(hit) if hit else {}
    part = dict(reason=classify(row, info["shape"]), elapsed_ms=row["elapsed_ms"],
                load_ms=shape.get("at_ms"), slots=shape.get("slots"), bits=shape.get("bits"),
                relations=shape.get("relations"), clauses=shape.get("clauses"),
                ice_stop=first.get("reason"), ice_ms=first.get("ms"),
                ice_rounds=first.get("rounds"), ice_samples=first.get("samples"),
                ice_select_ms=first.get("select_ms"), attempts=sum(e["event"]=="ice" for e in row["events"]),
                tail_ms=round(max(0, row["elapsed_ms"]-tail["at_ms"]),3) if tail else None,
                pair_choice=pair.get("last"), local_choice=loc.get("last"),
                cert_error=event(row, "certificate-error").get("cause"))
    for prefix, stats, keys in (
        ("ctx", ctx, "stop rounds regions elapsed_ms refinement_stop"),
        ("loc", ls, "stop elapsed_ms cutpoints backward_stop backward_rounds mask_columns "
                    "mask_rounds local_rounds mask_samples edge_checks edge_hits refinement_stop"),
        ("pair", ps, "stop elapsed_ms rounds expanded_rounds rows_scanned seed_samples queries"),
        ("focus", ps.get("focus", {}), "stop rounds elapsed_ms"),
        ("collision", probe, "points omitted_bits omitted_axes separation example"),
    ):
        part.update({prefix+"_"+k: stats.get(k) for k in keys.split()})
    for k in ("early", "first_smt", "context_smt", "disjunction_smt", "location_smt",
              "compression", "backward", "mask_select", "local_total", "certificate",
              "edge_query", "pair_select", "guard_select"):
        part[k+"_ms"] = costs.get(k)
    return part


def depth_summary(row):
    searches = {}
    for e in row["events"]:
        if e["event"] == "search":
            if e["n"] in searches:
                raise ValueError("duplicate unrolling")
            searches[e["n"]] = []
        if e["event"] == "probe":
            steps = searches[e["n"]]
            if e["depth"] != len(steps) or (steps and steps[-1]["found"]):
                raise ValueError("non-contiguous BMC record")
            steps.append(e)
    probes = [p for group in searches.values() for p in group]
    reached = {f"unsat_{s}s":max((p["depth"] for p in probes if not p["found"]
                                    and p["at_ms"] <= s*1000), default=None)
               for s in (10,30,60,120) if row["limit_ms"] >= s*1000}
    found = [p["depth"] for p in probes if p["found"]]
    end = event(row, "end")
    return dict(mode=row["mode"], limit_ms=row["limit_ms"], status=row["status"],
                elapsed_ms=row["elapsed_ms"], cpu_ms=row["cpu_ms"], peak_kib=row["peak_kib"],
                searches=len(searches), checks=len(probes),
                repeated=len(probes)-len({p["depth"] for p in probes}),
                **{f"unsat_{s}s":reached.get(f"unsat_{s}s") for s in (10,30,60,120)},
                first_sat=found[0] if found else None, reason=end.get("reason", "wall time limit"))
