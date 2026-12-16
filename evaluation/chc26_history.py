"""Conservative static comparison with earlier LoopInv inputs, without solver checks."""

import json
from itertools import permutations

from .chc26_source import ROOT, sha
from .chc26_structure import Rule, expand, expressions, flatten, op

HISTORY = ("b1/core", "b1/extended-dev", "b1/challenge", "b1/extended-test", "b1/holdout",
           "b2/b2-dev", "m5/synthetic-modular", "deep-reachability/dev",
           "synthetic-falsification/dev", "synthetic-falsification/test", "aeval/dev", "aeval/test")


def previous():
    from loopinv.shear import Shear, rewrite_spec
    from loopinv.m42bc import scale_inputs
    for group in HISTORY:
        doc = json.loads((ROOT / "benchmarks" / (group+".json")).read_bytes())
        for case in doc["cases"] if isinstance(doc, dict) else doc:
            spec = case["spec"]
            name = group+"/"+case["name"]
            yield name, spec
            if "target" in case and "original_only" not in case:
                for k in doc["coefficients"]:
                    shear = Shear(case["target"], case["source"], k, case["new_name"])
                    yield name+"/"+str(k), rewrite_spec(spec, tuple(spec["variables"]), shear)
    for c in scale_inputs():
        yield f"scale/{c.split}/{c.name}/{c.coefficient}", c.spec


def previous_rules(spec):
    # Build the historical ASTs only. No call to synthesize, check, query or solve.
    from .reachability import parse
    loop = parse(spec)
    xs, ys = tuple(map(str, loop.state)), tuple(map(str, loop.next_state))
    sorts = dict.fromkeys(xs+ys, "Int")
    here, there = ("I", *xs), ("I", *ys)

    def ast(expr):
        return expand(expressions(expr.sexpr())[0], {})

    init, guard, step, exit_, post = map(ast, (loop.precondition, loop.guard, loop.transition,
                                              loop.exit_condition, loop.postcondition))
    yield Rule(sorts, (), here, (init,))
    for branch in flatten(step, "or"):
        yield Rule(sorts, here, there, (guard, branch))
    yield Rule(sorts, here, (), (exit_, ("not", post)))


def linear(term, mapping):
    if isinstance(term, str):
        return {mapping[term]: 1} if term in mapping else {"": int(term)}
    operator, *args = term
    if operator not in ("+", "-", "*"):
        raise ValueError("not affine")
    terms = [linear(x, mapping) for x in args]
    if operator == "*":
        left, right = terms
        if left.keys() - {""}:
            left, right = right, left
        if left.keys() - {""}:
            raise ValueError("nonlinear")
        return {k: v*left.get("", 0) for k, v in right.items()}
    result = {}
    for i, form in enumerate(terms):
        for k, v in form.items():
            sign = -1 if operator == "-" and (i or len(terms) == 1) else 1
            result[k] = result.get(k, 0) + v*sign
    return result


def formula(t, names, invert=False):
    k = op(t)
    if k in ("true", "false"):
        return str((k == "true") != invert)
    if k == "not":
        return formula(t[1], names, not invert)
    if k in ("and", "or"):
        conjunct = (k == "and") != invert
        neutral = str(conjunct)
        parts = sorted({formula(x, names, invert) for x in flatten(t, k)} - {neutral})
        if not parts:
            return neutral
        return parts[0] if len(parts) == 1 else ("and" if conjunct else "or")+repr(parts)
    if k not in ("=", "distinct", "<", "<=", ">", ">=") or len(t) != 3:
        raise ValueError("not a linear comparison")
    form = linear(("-", t[1], t[2]), names)
    if k in ("=", "distinct"):
        sign = next((v for _, v in sorted(form.items()) if v), 1) < 0
        cmp = "!=" if (k == "distinct") != invert else "="
    else:
        sign = (k in (">", ">=")) != invert
        if (k in ("<", ">")) != invert:
            form[""] = form.get("", 0) + (-1 if sign else 1)
        cmp = "<="
    return cmp + repr(sorted((k, -v if sign else v) for k, v in form.items() if v))


def relation_key(rules, n, order=None):
    """Normalize Init, a union of transitions and Bad over a fixed coordinate order."""
    parts = set()
    for r in rules:
        names, aliases = {}, []
        for atom, tag in ((r.src, "x"), (r.dst, "y" if r.src else "x")):
            for i, v in enumerate(atom[1:]):
                key = tag+str(order[i] if order is not None else i)
                if v in names:
                    aliases.append(("=", v, "@"+key))
                    names["@"+key] = key
                else:
                    names[v] = key
        parts.add((r.kind, formula(("and", *r.tests, *aliases), names)))
    return sha(repr((n, sorted(parts))).encode())


def history_index():
    index, unsupported, total = {}, 0, 0
    for name, spec in previous():
        total += 1
        try:
            key = relation_key(list(previous_rules(spec)), len(spec["variables"]))
        except ValueError:
            unsupported += 1
            continue
        index.setdefault(key, name)
    return index, dict(total=total, outside_affine=unsupported, unique_affine=len(index))


def lookup(rules, stats, index):
    if (stats["relations"] != 1 or stats["bool_state"] or stats["locals"] or
            not stats["recursive"] or stats["ite"] or stats["mod"] or stats["div"]):
        return "", False
    n = stats["max_arity"]
    try:
        for order in permutations(range(n)) if n <= 5 else [None]:
            found = index.get(relation_key(rules, n, order))
            if found:
                return found, True
    except ValueError:
        return "", False
    return "", True
