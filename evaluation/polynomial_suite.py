"""Synthetic-Polynomial. Generate LIA Horn systems with quadratic reference models."""
from dataclasses import dataclass, asdict
from hashlib import sha256
import json

import z3

from loopinv.chc import parse_chc
from loopinv.ice import Budget
from loopinv.relation_model import encode
from loopinv.trace import certify


FAMILIES = ("swap", "triangle", "odd", "signed")


@dataclass(frozen=True)
class Case:
    family: str
    scale: int
    shear: int
    bug: bool

    @property
    def name(self):
        version = "shear" if self.shear else "plain"
        return f"{self.family}-{self.scale}-{version}-{'bug' if self.bug else 'safe'}"

    @property
    def plain(self):
        return Case(self.family, self.scale, 0, self.bug)

    def render(self):
        k, h = self.scale, self.shear
        start = "m" if self.family == "swap" else "n"
        cond, left, right = {
            "swap": ("(and (>= n 0) (>= m 0))", "m", "n"),
            "triangle": ("(and (= m n) (>= n 0))", "(* 2 i)", "(* 2 (+ (- n i) 1))"),
            "odd": ("(and (= m n) (>= n 0))", "(- (* 2 i) 1)", "n"),
            "signed": ("(= m n)", "(* 2 i)", "(+ n 1)"),
        }[self.family]
        t = str(h) if h >= 0 else f"(- {-h})"
        def shift(x):
            return f"(* {t} {x})" if h else "0"
        fault = " (ite (= i 3) 1 0)" if self.bug else ""
        extra = int(self.family == "signed")
        x = f"(- (+ a (* {k} {left}) {extra}) {t})"
        y = f"(- (+ b (* {k} {right}) {extra}{fault}) {t})"
        init = f"(R n m n {shift('n')} 0)"
        move = f"(S n m {start} (- a {shift('i')}) {shift(start)})"
        rules = [
            (cond, init),
            ("(and (R n m i a b) (> i 0))", f"(R n m (- i 1) {x} b)"),
            ("(and (R n m i a b) (<= i 0))", move),
            ("(and (S n m i a b) (> i 0))", f"(S n m (- i 1) a {y})"),
            (f"(and (S n m i a b) (<= i 0) (not (= a (- b {shift('i')}))))", "false"),
        ]
        lines = ["(set-logic HORN)"] + [
            f"(declare-fun {r} (Int Int Int Int Int) Bool)" for r in "RS"]
        for index, (guard, target) in enumerate(rules):
            args = "nm" if index == 0 else "nmiab"
            names = " ".join(f"({v} Int)" for v in args)
            lines.append(f"(assert (forall ({names}) (=> {guard} {target})))")
        return ("\n".join(lines) + "\n(check-sat)\n").encode()

    def potential(self, c, n, m):
        """Remaining sums, derived independently from each loop's increments."""
        k = self.scale
        return {
            "swap": (k*c*m, k*c*n),
            "triangle": (k*c*(c+1), k*c*(2*n+1-c)),
            "odd": (k*c*c, k*c*n),
            "signed": (k*c*(c+1)+c, k*c*(n+1)+c),
        }[self.family]

    def reference(self, p):
        h = self.shear
        pcs = {str(d.name()): i for i, d in enumerate(p.layout.relations)}
        if self.bug:
            n, m = 4, 3 if self.family == "swap" else 4
            total = self.potential(n, n, m)[0]
            points = [(pcs["R"], n, m, i, total-self.potential(i, n, m)[0]+h*i, 0)
                      for i in range(n, -1, -1)]
            for j in range(m, -1, -1):
                b = total-self.potential(j, n, m)[1]+h*j+int(j < 3)
                points.append((pcs["S"], n, m, j, total, b))
            return certify(p.loop, points, "reference", Budget(5000))

        n, m, i, a, b = p.loop.state[1:]
        left, right = self.potential(i, n, m)
        total = self.potential(n, n, m)[0]
        domain = z3.And(n >= 0, m >= 0 if self.family == "swap" else m == n, i >= 0)
        r = z3.And(domain, i <= n, b == 0, a-h*i+left == total)
        s = z3.And(domain, i <= m, a == total, b-h*i+right == a)
        if self.family == "signed":
            skip = z3.And(n < 0, m == n, i == n)
            r = z3.Or(r, z3.And(skip, a == h*i, b == 0))
            s = z3.Or(s, z3.And(skip, a == 0, b == h*i))
        return encode({pcs["R"]: r, pcs["S"]: s}, 2, Budget(5000))


def cases():
    for family in FAMILIES:
        for k, h in enumerate((2, -1, 1), 1):
            for shift in (0, h):
                for bug in (False, True):
                    yield Case(family, k, shift, bug)


def equivalence(base, variant, h):
    """Check conjugacy on all states. In each location the inverse subtracts h*i."""
    if ([str(x.name()) for x in base.layout.relations] != ["R", "S"] or
            base.layout.describe() != variant.layout.describe()):
        raise ValueError("incompatible frames")
    def mapping(src, dst):
        pc, n, m, i, a, b = src
        after = (pc, n, m, i, a+z3.If(pc == 0, h*i, 0), b+z3.If(pc == 1, h*i, 0))
        return list(zip(dst, after, strict=True))
    x, y = base.loop, variant.loop
    pairs = mapping(x.state, y.state) + mapping(x.next_state, y.next_state)
    def formulas(loop):
        return (loop.precondition, z3.And(loop.guard, loop.transition),
                z3.And(loop.exit_condition, z3.Not(loop.postcondition)))
    for a, b in zip(formulas(x), formulas(y), strict=True):
        solver = z3.Solver()
        solver.add(a != z3.substitute(b, *pairs))
        if Budget(3000).check(solver, "verification") != z3.unsat:
            raise ValueError("inequivalent coordinate change")


def suite(root, write=False):
    paths = root/"inputs"
    ref = root/"references.jsonl"
    if write:
        paths.mkdir(parents=True, exist_ok=False)
    archive = {} if write else {r["name"]: r for r in map(json.loads, ref.read_text().splitlines())}
    records, payloads = [], {}
    for c in cases():
        raw = c.render()
        path = paths/(c.name+".smt2")
        if write:
            path.write_bytes(raw)
        if path.read_bytes() != raw:
            raise ValueError("modified input "+c.name)
        digest = sha256(raw).hexdigest()
        if digest in payloads:
            raise ValueError("duplicate input")
        p = parse_chc(raw.decode())
        if c.shear:
            equivalence(parse_chc(c.plain.render().decode()), p, c.shear)
        proof = c.reference(p) if write else archive[c.name]["certificate"]
        if c.bug:
            p.check_trace(proof)
        else:
            p.check_invariant(proof)
        record = dict(name=c.name, sha256=digest, **asdict(c), certificate=proof)
        records.append(record)
        payloads[digest] = (c, raw)
    if {f.stem for f in paths.glob("*.smt2")} != {c.name for c in cases()}:
        raise ValueError("wrong file set")
    text = "".join(json.dumps(r, separators=(",", ":"))+"\n" for r in records)
    if write:
        with ref.open("x") as f:
            f.write(text)
    if ref.read_text() != text:
        raise ValueError("wrong references")
    return payloads
