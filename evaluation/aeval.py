"""Import the two pinned AE-VAL three-rule encodings, checking each relation separately."""

from __future__ import annotations

import argparse
import hashlib
import io
import json
import urllib.request
import zipfile
from dataclasses import replace
from itertools import permutations
from pathlib import Path

import z3
from z3.z3util import get_vars

from loopinv import m41, m5, model, suites
from . import synthetic

ROOT = Path(__file__).resolve().parents[1] / "benchmarks/aeval"
CACHE = Path("build/aeval")
SOURCES = {
    "aeval-benchmarks": ("88ba27f8ce40a653919958e9d1abc79490cee8b0",
                          "639ee2eb25f6c49a0a35ec2b7d92ce15fc8c11c6c62da3eb963c5658014b040a"),
    "aeval-unsafe": ("de86ef1051b1c521b8c04f5c30c13f417d339529",
                     "c790bedcaddbd519de44798ba63e9e06f20a45514f443521e29611e56c523936"),
}


def files(repo, cache=CACHE):
    revision, expected = SOURCES[repo]
    path = cache / f"{repo}.zip"
    if not path.exists():
        with urllib.request.urlopen(f"https://codeload.github.com/chc-comp/{repo}/zip/{revision}",
                                    timeout=60) as response:
            data = response.read()
        if hashlib.sha256(data).hexdigest() != expected:
            raise ValueError(f"unexpected archive for {repo}")
        cache.mkdir(exist_ok=True, parents=True)
        path.write_bytes(data)
    data = path.read_bytes()
    if hashlib.sha256(data).hexdigest() != expected:
        raise ValueError(f"archive checksum mismatch for {repo}")
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        prefix = f"{repo}-{revision}/" + ("multi-phase/" if repo == "aeval-benchmarks" else "")
        names = {f"{prefix}s_split_{i:02}.smt2" for i in range(1, 55)}
        if {p for p in archive.namelist() if p.endswith(".smt2")} != names:
            raise ValueError("incomplete AE-VAL collection")
        return [archive.read(p) for p in sorted(names)]


def clause(rule):
    if z3.is_quantifier(rule):
        if not rule.is_forall() or any(rule.var_sort(i) != z3.IntSort() for i in range(rule.num_vars())):
            raise ValueError("expected integer universal clause")
        args = [z3.Int(rule.var_name(i)) for i in reversed(range(rule.num_vars()))]
        rule = z3.substitute_vars(rule.body(), *args)
    return rule.children() if z3.is_implies(rule) else (z3.BoolVal(True), rule)


def conjuncts(expr):
    return expr.children() if z3.is_and(expr) else [expr]


def read_rules(text, unsafe):
    if unsafe:
        rules = z3.parse_smt2_string(text)
    else:
        fp = z3.Fixedpoint()
        queries = fp.parse_string(text)
        if len(queries) != 1 or str(queries[0]) != "fail":
            raise ValueError("unexpected query")
        rules = fp.get_rules()
    if len(rules) != 3:
        raise ValueError("expected exactly three rules")
    (pre, init), (body, head), (error, fail) = map(clause, rules)
    inv, *eqs = conjuncts(body)
    at_exit, *bad = conjuncts(error)
    if (any(str(a.decl()) != "inv" for a in [init, inv, head, at_exit])
            or not at_exit.eq(inv) or not (z3.is_false(fail) if unsafe else str(fail) == "fail")
            or not bad or not all(z3.is_eq(e) for e in eqs)):
        raise ValueError("unexpected Horn clause shape")
    current = inv.children()
    if not init.eq(inv):
        if not z3.is_true(pre) or not all(z3.is_int_value(x) for x in init.children()):
            raise ValueError("unsupported initialization")
        pre = z3.And(*(x == y for x, y in zip(current, init.children(), strict=True)))
    if any(not z3.is_const(v) or not str(v).endswith("0") for v in current):
        raise ValueError("unexpected state arguments")
    # A head may reuse body arguments for unchanged coordinates.
    names = [str(v)[:-1] for v in current]
    now = [z3.Int(n) for n in names]
    later = [z3.Int("__next_" + n) for n in names]
    rename = list(zip(current, now))
    for x, y, nxt in zip(current, head.children(), later, strict=True):
        if not y.eq(x):
            if str(y) != str(x)[:-1] + "1":
                raise ValueError("unexpected next-state argument")
            rename.append((y, nxt))

    def renamed(expr):
        value = z3.substitute(expr, *rename)
        if any(str(v) not in {str(x) for x in now + later} for v in get_vars(value)):
            raise ValueError("unmapped local variable")
        return value

    eqs = [renamed(e) for e in eqs]
    # Keep the original simultaneous equations for the independent XOR check.
    step = z3.And(*eqs, *(nxt == renamed(y) for nxt, y in zip(later, head.children())))
    bad = [renamed(e) for e in bad]
    if not all(str(v) in names for expr in [renamed(pre), *bad] for v in get_vars(expr)):
        raise ValueError("unexpected next-state dependence")
    definitions = {str(e.arg(0)): e.arg(1) for e in eqs}
    if len(definitions) != len(eqs) or set(definitions) != {str(v) for _, v in rename[len(names):]}:
        raise ValueError("unsupported transition constraints")
    updates = [definitions.get(str(v), x) for v, x in zip(later, now)]
    # Inline same-step dependencies such as w1 = ite(z1 > 0, ..., ...).
    for _ in later:
        updates = [z3.substitute(u, *zip(later, updates)) for u in updates]
    if any(str(v) not in names for u in updates for v in get_vars(u)):
        raise ValueError("cyclic next-state dependence")
    return names, renamed(pre), step, bad, updates


def query(expr):
    solver = z3.Solver()
    solver.set(timeout=5000)
    solver.add(expr)
    answer = solver.check()
    if answer == z3.unknown:
        raise ValueError("inconclusive import check")
    return str(answer)


def split_ites(updates, path=()):
    def find(expr):
        if z3.is_app_of(expr, z3.Z3_OP_ITE):
            return expr
        for child in expr.children():
            result = find(child)
            if result is not None:
                return result
        return None

    for update in updates:
        choice = find(update)
        if choice is not None:
            for cond, value in [(choice.arg(0), choice.arg(1)), (z3.Not(choice.arg(0)), choice.arg(2))]:
                if query(z3.And(*path, cond)) == "sat":
                    yield from split_ites([z3.substitute(u, (choice, value)) for u in updates],
                                          (*path, cond))
            return
    yield z3.And(*path) if path else z3.BoolVal(True), updates


def infix(expr):
    if z3.is_int_value(expr) or z3.is_const(expr):
        return str(expr)
    op = expr.decl().name()
    parts = [infix(x) for x in expr.children()]
    if op == "not" or (op == "-" and len(parts) == 1):
        return f"({op} {parts[0]})"
    if op not in ("+", "-", "*", "=", "<=", "<", ">", ">=", "and", "or"):
        raise ValueError(f"unsupported operator {op}")
    return "(" + (" " + ("==" if op == "=" else op) + " ").join(parts) + ")"


def extended(expr):
    return expr.decl().kind() in (z3.Z3_OP_IDIV, z3.Z3_OP_MOD) or any(extended(x) for x in expr.children())


def encode(expr):
    return {"smt2": expr.sexpr()} if extended(expr) else infix(expr)


def parse_extended(spec, module=model):
    """Keep div/mod exact in the teacher. Only affine pieces supply linear hints."""
    def hint(value):
        return value if isinstance(value, str) else "True"

    branches = [dict(when=hint(b["when"]),
                     updates={k: v for k, v in b["updates"].items() if isinstance(v, str)})
                for b in spec["branches"]]
    loop = module.parse_loop(dict(spec, exit=hint(spec["exit"]), branches=branches))
    env = dict(zip(loop.names, loop.state))

    def exact(value, default, variable=None):
        if isinstance(value, str):
            return default
        term = value["smt2"]
        if variable is not None:
            term = f"(= {variable} {term})"
        formulas = z3.parse_smt2_string(f"(assert {term})", decls=env)
        if len(formulas) != 1:
            raise ValueError("expected a single SMT expression")
        return formulas[0].arg(1) if variable is not None else formulas[0]

    full = []
    nonaffine = False
    for branch, alt in zip(spec["branches"], loop.transition.children(), strict=True):
        guard, *eqs = alt.children()
        condition = exact(branch["when"], guard)
        for j, name in enumerate(loop.names):
            value = branch["updates"][name]
            if isinstance(value, dict):
                nonaffine = True
                eqs[j] = loop.next_state[j] == exact(value, None, name)
        full.append(z3.And(condition, *eqs))
    syntax = replace(loop.syntax, updates=()) if nonaffine else loop.syntax
    return replace(loop, transition=z3.Or(*full), explicit_exit=exact(spec["exit"], loop.explicit_exit),
                   deltas=None if nonaffine else loop.deltas, syntax=syntax)


def relations(loop):
    return loop.precondition, z3.And(loop.guard, loop.transition), z3.And(loop.exit_condition, z3.Not(loop.postcondition))


def validate(original, loop):
    checks = {name: query(z3.Xor(a, b)) for name, a, b in
              zip(("initial", "step", "bad"), original, relations(loop), strict=True)}
    if set(checks.values()) != {"unsat"}:
        raise ValueError(f"conversion mismatch {checks}")
    return checks


def convert(text, unsafe):
    names, pre, step, bad, updates = read_rules(text, unsafe)
    branches = [dict(when=encode(g), updates=dict(zip(names, map(encode, rhs))))
                for g, rhs in split_ites(updates)]
    exit_guard = z3.And(*bad[:-1]) if len(bad) > 1 else z3.BoolVal(True)
    post = bad[-1].arg(0) if z3.is_not(bad[-1]) else z3.Not(bad[-1])
    if extended(post):
        exit_guard, post = z3.And(*bad), z3.BoolVal(False)
    spec = dict(variables=names, pre=infix(pre), guard="True", branches=branches,
                exit=encode(exit_guard), post=infix(post))
    if any(extended(x) for x in [*updates, *bad]):
        spec["format"] = "aeval-smt"
        loop = parse_extended(spec)
    else:
        loop = model.parse_loop(spec)
    return spec, loop, validate((pre, step, z3.And(*bad)), loop)


# Groups fixed from syntax before measurement. Each includes BOTH safety variants.
FAMILIES = {
    "threshold": (1, 2, 42, 44, 51, 52, 54),
    "window": (43, 45, 47, 48, 49),
    "relative-rate": (3, 7, 17, 35),
    "accumulator": (4, 29, 37),
    "periodic-guard": (8, 11, 12, 21, 22, 24, 31, 32, 40, 41),
    "switch-stride": (9, 10, 46),
    "feedback": (34, 36, 38, 39),
    "wrapping": (14, 15, 16, 25, 33, 50, 53),
    "geometric": (5, 18, 19, 30),
    "quotient-threshold": (23, 26, 27, 28),
    "sign-flip": (6, 13, 20),
}
HELD = {"wrapping", "geometric", "quotient-threshold", "sign-flip"}
# Related patterns in the LaM4Inv development set stay on the development side.
RELATED = {1: "lam4inv_297", 48: "lam4inv_296"}


def earlier():
    paths = [*m41.MANIFESTS.values(), *(suites.ROOT / f"{s}.json" for s in suites.FINAL), m5.MANIFEST]
    for path in paths:
        for case in json.loads(path.read_text())["cases"]:
            yield case["name"], model.parse_loop(case["spec"])
    for case in synthetic.load_cases("dev"):
        yield case["name"], model.parse_loop(case["spec"])


class Index:
    """Filter by coordinate ranges of P. Confirm equivalence up to every viable permutation."""

    def __init__(self):
        self.buckets = {}
        self.tested = 0

    def add(self, name, loop, check=True):
        from loopinv.lam4inv import bounds
        if len(loop.names) > 4:
            return None
        key = tuple(bounds(loop.precondition, x) for x in loop.state)
        bucket = self.buckets.setdefault(tuple(sorted(key)), [])
        if check:
            for old, other, ranges in bucket:
                for perm in permutations(range(len(key))):
                    if any(key[i] != ranges[p] for i, p in enumerate(perm)):
                        continue
                    rename = [(a[i], b[p]) for i, p in enumerate(perm) for a, b in (
                        (loop.state, other.state), (loop.next_state, other.next_state))]
                    self.tested += 1
                    if all(query(z3.Xor(z3.substitute(x, *rename), y)) == "unsat"
                           for x, y in zip(relations(loop), relations(other))):
                        return old
        bucket.append((name, loop, key))
        return None


def generate(root, cache=CACHE):
    groups = {i: family for family, ids in FAMILIES.items() for i in ids}
    if set(groups) != set(range(1, 55)) or sum(map(len, FAMILIES.values())) != 54:
        raise ValueError("incomplete or overlapping family partition")
    index = Index()
    old = list(earlier())
    for name, loop in old:
        index.add(name, loop, False)
    sources = [files(repo, cache) for repo in SOURCES]
    splits = {"dev": [], "test": []}
    labels = {}
    ledger = []
    for i, pair in enumerate(zip(*sources, strict=True), 1):
        family = groups[i]
        split = "test" if family in HELD else "dev"
        pair_cases, loops, records = [], [], []
        for j, raw in enumerate(pair):
            name = f"split_{i:02}_{'ab'[j]}"
            spec, loop, checks = convert(raw.decode(), bool(j))
            duplicate = index.add(name, loop)
            records.append(dict(name=name, source=list(SOURCES)[j], sha256=hashlib.sha256(raw).hexdigest(),
                                checks=checks, duplicate_of=duplicate, format=spec.get("format", "native")))
            pair_cases.append(dict(name=name, family=family, pair=i, spec=spec))
            loops.append(loop)
        a, b = map(relations, loops)
        paired = dict(entry_mismatch=query(z3.Xor(a[0], b[0])), step_mismatch=query(z3.Xor(a[1], b[1])),
                      bad_overlap=query(z3.And(a[2], b[2])))
        if set(paired.values()) != {"unsat"}:
            raise ValueError(f"inconsistent AE-VAL pair {i}: {paired}")
        if any(r["duplicate_of"] for r in records):
            split = "duplicate"
        if split != "duplicate":
            splits[split].extend(pair_cases)
            labels.update({c["name"]: status for c, status in zip(pair_cases, ("PROVED", "VIOLATED"))})
        ledger.append(dict(pair=i, split=split, family=family, related=RELATED.get(i), records=records, **paired))
    hashes = {}
    for key, value in {**splits, "references": labels, "selection": ledger}.items():
        filename = f"{key}.json"
        suites.dump(root / filename, value)
        hashes[filename] = m41.digest(root / filename)
    suites.dump(root / "manifest.json", dict(name="AE-VAL Multi-Phase / AE-VAL Unsafe",
                sources={r: dict(commit=s, archive_sha256=h) for r, (s, h) in SOURCES.items()},
                earlier_inputs=len(old), candidate_permutations=index.tested,
                counts={k: len(v) for k, v in splits.items()}, sha256=hashes,
                importer_sha256=m41.digest(Path(__file__))))
    print({key: len(value) for key, value in splits.items()})


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", type=Path, default=ROOT)
    parser.add_argument("--cache", type=Path, default=CACHE)
    args = parser.parse_args()
    generate(args.output_dir, args.cache)
