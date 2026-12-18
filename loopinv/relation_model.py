"""Round-trip location-indexed Boolean terms, preserving SMT-LIB let sharing."""

from __future__ import annotations

import json
import re

import z3

from .relational import nodes

PREFIX = "loopinv-relations-v1:"
MAX_LENGTH = 1 << 20
_LEXEME = re.compile(r"\(|\)|[^()\s]+")
_ATOM = re.compile(r"(?:[0-9]+|x[0-9]+|a![0-9]+)")
_OPS = frozenset("true false let and or xor not => ite = distinct <= >= < > + - * mod div".split())


def _term(text):
    """Admit exactly one term. Never interpret user text as a solver command."""
    depth = 0
    done = False
    for match in _LEXEME.finditer(text):
        token = match.group()
        if done:
            raise ValueError("multiple expressions in relation model")
        if token == "(":
            depth += 1
        elif token == ")":
            depth -= 1
        elif token not in _OPS and not _ATOM.fullmatch(token):
            raise ValueError("unexpected token in relation model")
        if depth < 0:
            raise ValueError("unbalanced relation model")
        done = depth == 0
    if not done:
        raise ValueError("incomplete relation model")
    return "(assert "+text+")"


def encode(inv, count, budget):
    if set(inv) != set(range(count)):
        raise ValueError("incomplete restored model")
    terms = []
    size = 0
    for i in range(count):
        budget.remaining_ms()
        # Z3 prints common subexpressions as let-bindings. There are no string
        # literals or quoted names in this internal integer frame.
        term = " ".join(inv[i].sexpr().split())
        size += len(term)
        if size > MAX_LENGTH:
            raise ValueError("relation certificate too large")
        terms.append(term)
    return PREFIX+json.dumps(terms,separators=(",",":"))


def decode(text, slots, count, budget):
    budget.remaining_ms()
    if not text.startswith(PREFIX) or len(text)>MAX_LENGTH+3*count+len(PREFIX)+1:
        raise ValueError("invalid relation certificate")
    try:
        terms = json.loads(text[len(PREFIX):])
        if (not isinstance(terms,list) or len(terms)!=count or not count
                or any(type(t) is not str for t in terms)):
            raise ValueError("expected one expression per relation")
        assertions = "\n".join(_term(t) for t in terms)
        budget.remaining_ms()
        expressions = tuple(z3.parse_smt2_string(assertions,decls={str(x):x for x in slots}))
    except (z3.Z3Exception,RecursionError) as exc:
        raise ValueError("malformed relation expression") from exc
    if len(expressions)!=count:
        raise ValueError("wrong number of relations")
    allowed = set(slots)
    for i,node in enumerate(nodes(expressions)):
        if i%256 == 0:
            budget.remaining_ms()
        if not z3.is_app(node):
            raise ValueError("unexpected binder")
        kind = node.decl().kind()
        if kind==z3.Z3_OP_UNINTERPRETED and node not in allowed:
            raise ValueError("foreign symbol")
        if kind in (z3.Z3_OP_MOD,z3.Z3_OP_IDIV):
            d = z3.simplify(node.arg(1))
            if not z3.is_int_value(d) or d.as_long()<=0:
                raise ValueError("expected a positive constant divisor")
    budget.remaining_ms()
    return expressions
