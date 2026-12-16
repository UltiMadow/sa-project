"""Pure syntax inspection of linear Horn clauses. No SMT execution or model checking."""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass

TOKEN = re.compile(r';[^\n]*|\|[^|]*\||"(?:[^"]|"")*"|[()]|[^\s();|"]+')
COMMUTATIVE = {"+", "*", "and", "or", "=", "distinct", "xor"}


def expressions(text):
    stack = [[]]
    for m in TOKEN.finditer(text):
        t = m.group()
        if t.startswith(";"):
            continue
        if t == "(":
            stack.append([])
        elif t == ")":
            if len(stack) == 1:
                raise ValueError("unbalanced SMT-LIB")
            value = tuple(stack.pop())
            stack[-1].append(value)
        else:
            stack[-1].append(t[1:-1] if t.startswith("|") else t)
    if len(stack) != 1:
        raise ValueError("unclosed SMT-LIB")
    return stack[0]


def op(term):
    return term[0] if isinstance(term, tuple) else term


def expand(term, env):
    """SMT-LIB let bindings are simultaneous. Keep shared terms as a DAG."""
    if isinstance(term, str):
        return env.get(term, term)
    if term[0] == "let":
        values = {name: expand(rhs, env) for name, rhs in term[1]}
        return expand(term[2], env | values)
    if term[0] == "!":
        return expand(term[1], env)
    return (term[0], *(expand(t, env) for t in term[1:]))


def flatten(term, operator="and"):
    if op(term) == operator:
        for t in term[1:]:
            yield from flatten(t, operator)
    elif term != "true" or operator != "and":
        yield term


def walk(terms):
    pending, seen = list(terms), set()
    while pending:
        t = pending.pop()
        if id(t) not in seen:
            seen.add(id(t))
            yield t
            if isinstance(t, tuple):
                pending.extend(t[1:])


def fingerprint(term, names, memo, *, abstract=False):
    """Typed, delimited atoms and fixed-length child digests. Keep noncommutative order."""
    if isinstance(term, str):
        if abstract and term.isdigit():
            term = "#integer"
        token = ("var:" + names[term]) if term in names else ("literal:" + term)
        return hashlib.sha256(token.encode()).digest()
    if id(term) not in memo:
        args = [fingerprint(x, names, memo, abstract=abstract) for x in term[1:]]
        if term[0] in COMMUTATIVE:
            args.sort()
        memo[id(term)] = hashlib.sha256(b"op:" + term[0].encode() + b"\0" + b"".join(args)).digest()
    return memo[id(term)]


@dataclass
class Rule:
    sorts: dict
    src: tuple
    dst: tuple
    tests: tuple

    @property
    def kind(self):
        if not self.dst:
            return "bad"
        return "step" if self.src else "init"

    def variables(self):
        return {t for t in walk(self.tests) if isinstance(t, str) and t in self.sorts}

    def key(self, relations, *, abstract=False):
        # Anchor variable names at the ordered body/head arguments before naming locals.
        columns = dict.fromkeys((*self.src[1:], *self.dst[1:]))
        columns.update(dict.fromkeys(self.sorts))
        names = {v: f"{self.sorts[v]}:{i}" for i, v in enumerate(columns)}

        def atom(t):
            return (relations[t[0]], *(names[v] for v in t[1:])) if t else ()

        memo = {}
        constraints = sorted(fingerprint(t, names, memo, abstract=abstract) for t in self.tests)
        return hashlib.sha256(repr((atom(self.src), atom(self.dst), constraints)).encode()).digest()


def parse(data):
    declarations, rules = {}, []
    for cmd in expressions(data):
        if cmd[0] in {"set-info", "set-logic", "check-sat", "exit"}:
            continue
        if cmd[0] == "declare-fun":
            _, name, sorts, result = cmd
            if result != "Bool" or name in declarations:
                raise ValueError("invalid predicate declaration")
            declarations[name] = sorts
            continue
        if cmd[0] != "assert":
            raise ValueError("unexpected command: " + cmd[0])
        expr, sorts = cmd[1], {}
        if op(expr) == "forall":
            sorts, expr = dict(expr[1]), expr[2]
        expr = expand(expr, {})
        body, head = expr[1:] if op(expr) == "=>" else ("true", expr)

        def atom(t):
            a = (t,) if isinstance(t, str) else t
            if (a[0] not in declarations or tuple(sorts.get(v) for v in a[1:]) != declarations[a[0]]):
                raise ValueError("invalid relation atom")
            return a

        tests, sources = [], []
        for t in flatten(body):
            if op(t) in declarations and op(t) not in sorts:
                sources.append(atom(t))
            else:
                tests.append(t)
        if len(sources) > 1:
            raise ValueError("nonlinear Horn clause")
        if any(op(t) in declarations and op(t) not in sorts for t in walk(tests)):
            raise ValueError("nested relation")
        rules.append(Rule(sorts, sources[0] if sources else (), () if head == "false" else atom(head),
                          tuple(tests)))
    if not rules or not any(not r.dst for r in rules):
        raise ValueError("missing query")
    return declarations, rules


def fold_sink(decls, rules):
    """Collapse only a zero-arity error sink with the sole use fail => false."""
    for q in rules:
        if (not q.dst and not q.tests and len(q.src) == 1
                and sum(r.src == q.src for r in rules) == 1):
            rules = [Rule(r.sorts, r.src, () if r.dst == q.src else r.dst, r.tests)
                     for r in rules if r is not q]
            decls = {k: v for k, v in decls.items() if k != q.src[0]}
            break
    return decls, rules


def cyclic(rules):
    edges = {(r.src[0], r.dst[0]) for r in rules if r.src and r.dst}
    while edges:
        removable = {x for x, _ in edges} - {y for _, y in edges}
        if not removable:
            return True
        edges = {(x, y) for x, y in edges if x not in removable}
    return False


def assignments(rule):
    """Resolve acyclic equalities to a fixed point. Never assume a missing update is identity."""
    inputs = set(rule.src[1:])
    outputs = set(rule.dst[1:]) - inputs
    names = rule.variables()
    unknown = (outputs | names) - inputs
    equations = []
    for term in rule.tests:
        if op(term) == "=" and len(term) == 3:
            _, x, y = term
            for lhs, rhs in ((x, y), (y, x)):
                if isinstance(lhs, str) and lhs in unknown:
                    deps = {v for v in walk([rhs]) if isinstance(v, str) and v in unknown}
                    equations.append((lhs, deps))
    bound = set()
    while True:
        more = {lhs for lhs, deps in equations if deps <= bound} - bound
        if not more:
            break
        bound.update(more)
    return outputs <= bound, (unknown - outputs) <= bound


def direct(rule):
    """Check for affine parallel assignments plus guards over the current state."""
    current = set(rule.src[1:])
    need = set(rule.dst[1:]) - current
    for term in rule.tests:
        if not any(t in rule.sorts and t not in current for t in walk([term]) if isinstance(t, str)):
            continue
        if op(term) != "=" or len(term) != 3:
            return False
        for lhs, rhs in (term[1:], term[1:][::-1]):
            if (isinstance(lhs, str) and lhs in need and
                    all(v in current or v not in rule.sorts for v in walk([rhs]) if isinstance(v, str))):
                need.remove(lhs)
                break
        else:
            return False
    return not need


def summarize(text):
    decls, clauses = parse(text)
    effective, rules = fold_sink(decls, clauses)
    active = {a[0] for r in rules for a in (r.src, r.dst) if a}
    state = {p: s for p, s in effective.items() if p in active}
    indexes = {p: (i, sorts) for i, (p, sorts) in enumerate(state.items())}
    keys = sorted(r.key(indexes) for r in rules)
    signature = hashlib.sha256(b"".join(keys)).hexdigest()
    # Group parameter changes and property mutations. Never collapse these as duplicates.
    template = sorted(r.key(indexes, abstract=True) for r in rules if r.kind != "bad")
    family_key = hashlib.sha256(b"".join(template)).hexdigest() if template else signature
    ops = {t[0] for t in walk(t for r in rules for t in r.tests) if isinstance(t, tuple)}
    steps = [r for r in rules if r.kind == "step"]
    init = sum(r.kind == "init" for r in rules)
    bad = sum(r.kind == "bad" for r in rules)
    arity = max(map(len, state.values()), default=0)
    bool_state = any("Bool" in s for s in state.values())
    locals_ = [r.variables() - set(r.src[1:]) - set(r.dst[1:]) for r in rules]
    bool_local = any(r.sorts[v] == "Bool" for r, vs in zip(rules, locals_) for v in vs)
    repeated = any(len(set(a[1:])) < len(a[1:]) for r in rules for a in (r.src, r.dst))
    updates = [assignments(r) for r in steps]
    recursive = cyclic(rules)
    if not recursive or not arity:
        tier, reason = "D", "no_recursive_state"
    elif len(state) != 1:
        tier, reason = "C", "multiple_relations"
    elif bool_state:
        tier, reason = "C", "boolean_state"
    elif not init or not bad or any(not r.src and not r.dst for r in rules):
        tier, reason = "D", "non_loop_query"
    elif (any(vs and r.kind != "step" for r, vs in zip(rules, locals_))
          or not all(eliminable for _, eliminable in updates)):
        tier, reason = "C", "local_variables"
    elif not all(full for full, _ in updates):
        tier, reason = "C", "relational_updates"
    elif repeated or any(locals_) or not all(direct(r) for r in steps):
        tier, reason = "B", "substitution"
    elif ops - {"and", "or", "not", "+", "-", "*", "=", "distinct", "<", "<=", ">=", ">"}:
        tier, reason = "B", "extended_terms"
    else:
        tier, reason = "A", "affine"
    return dict(tier=tier, reason=reason, predicates=len(decls), relations=len(state),
                max_arity=arity, rules=len(clauses), init=init, steps=len(steps), bad=bad,
                error_sink=int(len(clauses) != len(rules)), recursive=int(recursive),
                bool_state=int(bool_state), bool_local=int(bool_local), locals=sum(map(len, locals_)),
                ite=int("ite" in ops), div=int("div" in ops), mod=int("mod" in ops),
                unresolved_updates=sum(not full for full, _ in updates), normalized=signature,
                template=family_key), rules
