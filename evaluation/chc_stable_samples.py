"""Offline consistency checks on saved ICE points. No result here is a CHC proof."""

from itertools import combinations, product

from .chc_residual_samples import consistent, convex, crossed, directions, points


def location(row):
    if not row:
        return ""
    if row["stop"] == "proved":
        return "proved"
    if row.get("rejected"):
        return "greedy" if row["viable"] else "conflict"
    if row["stop"] == "no hypothesis":
        return "rounds" if row["mask_rounds"] >= 192 else "time"
    if "large" in row["stop"] or "syntax" in row["stop"]:
        return "certificate"
    return "time" if "time" in row["stop"] or "unknown" in row["stop"] else "other"


def separator(row):
    if not row:
        return ""
    if row["stop"] == "proved":
        return "proved"
    if row.get("arithmetic") and row.get("rejected"):
        return "greedy" if row["viable"] else "conflict"
    if row["stop"] == "no hypothesis or round limit":
        return "rounds"
    return "time" if "time" in row["stop"] or "unknown" in row["stop"] else "other"


def cause(row):
    return separator(row.get("pair")) or location(row.get("location")) or "other"


def triples(slots):
    for idx in combinations(slots, 3):
        for signs in product((1, -1), repeat=3):
            yield tuple(zip(idx, signs))


def modular(states, slots):
    """Unary residue equalities for small moduli."""
    masks = set()
    for i in slots:
        for m in range(2, 9):
            for r in range(m):
                masks.add(sum(1 << j for j, p in enumerate(states) if p[i] % m != r))
    return masks - {0}


def local_fit(bank):
    """Project samples to their actual relation arities. Never identify two locations."""
    def state(point):
        i, raw = point
        n = bank["blocks"][str(i)]["width"]
        return (i, *raw[:n])

    examples = []
    for a, b in bank["observations"]:
        if a is None:
            examples.append(("initialization", state(b), None))
        elif b is None:
            examples.append(("exit", state(a), None))
        else:
            examples.append(("preservation", state(a), state(b)))
    samples = points(examples)
    base = set()
    extras = {k: set() for k in ("cuts", "or", "triples", "mod")}
    for key, block in bank["blocks"].items():
        idx = [i for i, p in enumerate(samples[0]) if p[0] == int(key)]
        if not idx:
            continue
        states = [samples[0][i][1:] for i in idx]
        slots = range(block["width"])
        linear = directions(states, block["axes"], block["constants"])
        columns = linear | {(1 << len(idx))-1}
        for a, b in zip(block["equalities"], block["bounds"], strict=True):
            columns.add(sum(1 << j for j, p in enumerate(states)
                            if sum(x*y for x, y in zip(a, p, strict=True)) != b))

        def lift(masks):
            return {sum(1 << i for j, i in enumerate(idx) if mask >> j & 1) for mask in masks}

        base.update(lift(columns))
        extras["cuts"].update(lift(directions(states, block["axes"])))
        extras["or"].update(lift(crossed(linear, linear)))
        extras["triples"].update(lift(directions(states, triples(slots), block["constants"])))
        extras["mod"].update(lift(modular(states, slots)))
    if consistent(samples, base):
        raise ValueError("cannot reproduce local mask conflict")
    result = {k: consistent(samples, base | extra) for k, extra in extras.items()}
    result["convex"] = convex(samples, [0])
    return result


def pair_fit(bank):
    samples = points(bank["examples"])
    states = samples[0]
    if set(bank["bits"]) != set(bank["guards"]):
        raise ValueError("unaccounted guard truncation")
    bits = {sum(1 << j for j, p in enumerate(states) if p[i] == value)
            for i in bank["bits"] for value in (0, 1)}
    slots = sorted(set(range(len(states[0])))-set(bank["bits"]))
    linear = directions(states, bank["axes"], bank["constants"])
    doubles = crossed(bits, bits)
    pairs = crossed(linear, linear)
    # Exact (unbounded-length) language of Separators for this bank. Repeated
    # guards/directions collapse to a simpler column or reject no point.
    base = bits | doubles | linear | crossed(bits | doubles, linear) | pairs
    if consistent(samples, base):
        raise ValueError("cannot reproduce pair conflict")
    tri = directions(states, triples(slots), bank["constants"])
    cuts = directions(states, bank["axes"])
    # Each extension below is additive. Keep the existing pair language fixed.
    extensions = dict(cuts=cuts | crossed(bits, cuts), triples=tri | crossed(bits, tri),
                      guarded_or=crossed(bits, pairs), mod=modular(states, slots),
                      three_bits=crossed(bits, doubles))
    return {k: consistent(samples, base | extra) for k, extra in extensions.items()}


def analyze(row):
    stage = cause(row)
    if stage == "conflict":
        return pair_fit(row["pair_bank"]) if "pair" in row else local_fit(row["local_bank"])
    if stage == "greedy" and "pair" in row:
        from .chc_stable_choices import sizes
        from loopinv.ice import Budget
        before, after = sizes(row["pair_bank"], Budget(30000))
        return dict(selected=before, kept=after)
    return {}
