"""SMT-LIB front end for linear Horn clauses over Int and Bool."""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, replace
from pathlib import Path

import z3

from .congruence import InvariantParser
from .ice import Budget, SearchStopped
from .model import Loop
from .relational import conjuncts, nodes, relational_loop, symbols
from .trace import SCHEMA, check_trace


class UnsupportedCHC(ValueError):
    """Well outside the supported fragment. This is never a safety decision."""


# Inspect top-level commands before calling the SMT parser. In particular do not pass
# include, set-option, reset, or query commands through to Z3.
_TOKEN = re.compile(r';[^\n]*|\|[^|]*\||"(?:[^"]|"")*"|[()]|[^\s();|"]+|\S')


def _assertions(text):
    text = text.lstrip("\ufeff")
    commands, checked, exited = [], False, False
    depth = start = 0
    name = None
    for token in _TOKEN.finditer(text):
        word = token.group()
        if word.startswith(";"):
            continue
        if word == "(":
            if not depth:
                start, name = token.start(), None
            depth += 1
        elif word == ")":
            depth -= 1
            if depth < 0:
                raise ValueError("unmatched closing parenthesis")
            if not depth:
                command = text[start:token.end()]
                if exited or (checked and name != "exit"):
                    raise UnsupportedCHC("expected a single final check-sat")
                if name in ("assert", "declare-fun", "declare-const"):
                    commands.append(command)
                elif name == "set-logic":
                    if not re.fullmatch(r"\(\s*set-logic\s+HORN\s*\)", command):
                        raise UnsupportedCHC("expected set-logic HORN")
                elif name == "check-sat":
                    checked = True
                elif name == "exit":
                    exited = True
                elif name != "set-info":
                    raise UnsupportedCHC(f"unsupported SMT-LIB command: {name}")
        elif not depth:
            raise ValueError("unexpected token outside a command")
        elif depth == 1 and name is None:
            name = word
    if depth:
        raise ValueError("unclosed SMT-LIB command")
    try:
        return z3.parse_smt2_string("\n".join(commands))
    except z3.Z3Exception as exc:
        raise ValueError(f"invalid SMT-LIB: {exc}") from exc


def _encode(term):
    """Embed a native argument in the integer certificate language."""
    return z3.If(term, 1, 0) if z3.is_bool(term) else term


# Projecting a large local block can cost more than solving a concrete edge.
# Keep such witnesses scoped to their step. They are never state coordinates.
MAX_PROJECTED_LOCALS = 64


@dataclass(frozen=True)
class Layout:
    """Shared payload registers, with a location tag for multiple or nullary relations."""

    relations: tuple[z3.FuncDeclRef, ...]
    width: int

    @property
    def tagged(self):
        return len(self.relations) > 1 or self.width == 0

    @property
    def names(self):
        return (("pc",) if self.tagged else ()) + tuple(f"x{i}" for i in range(self.width))

    def vector(self, atom):
        """The canonical integer-frame layout before embedding native Boolean terms."""
        args = tuple(atom.children())
        if not self.tagged:
            return args
        pc = self.relations.index(atom.decl())
        padding = (z3.IntVal(0),) * (self.width - len(args))
        return (z3.IntVal(pc), *args, *padding)

    def describe(self):
        return tuple(dict(pc=i if self.tagged else None, relation=str(decl.name()),
                          sorts=tuple(str(decl.domain(j)) for j in range(decl.arity())))
                     for i, decl in enumerate(self.relations))


@dataclass(frozen=True)
class Rule:
    index: int
    variables: tuple
    source: z3.BoolRef | None
    target: z3.BoolRef | None
    condition: z3.BoolRef

    @property
    def kind(self):
        if self.target is None:
            return "bad"
        return "init" if self.source is None else "step"

    @property
    def deferred(self):
        if self.kind != "step" or len(self.variables) <= MAX_PROJECTED_LOCALS:
            return False
        direct = set(self.source.children() + self.target.children())
        return sum(v not in direct for v in self.variables) > MAX_PROJECTED_LOCALS

    def endpoints(self, state, after):
        if self.source is not None:
            yield self.source, state
        if self.target is not None:
            yield self.target, state if self.source is None else after

    def bindings(self, layout, state, after):
        for atom, frame in self.endpoints(state, after):
            yield from zip(layout.vector(atom), frame, strict=True)

    def reference(self, layout, state, after, budget):
        """Project native arguments independently of the compiler's frame builder."""
        equalities, bits, domains = [], [], []
        for atom, frame in self.endpoints(state, after):
            if layout.tagged:
                domains.append(frame[0] == layout.relations.index(atom.decl()))
                domains.extend(v == 0 for v in frame[1 + atom.num_args():])
                frame = frame[1:1 + atom.num_args()]
            for arg, value in zip(atom.children(), frame, strict=True):
                if z3.is_bool(arg):
                    # Eliminating dozens of Bool arguments against arithmetic
                    # expressions directly can cause exponential case splitting.
                    bit = z3.FreshBool("ref")
                    bits.append((bit, value != 0))
                    domains.append(z3.Or(value == 0, value == 1))
                    equalities.append(bit == arg)
                else:
                    equalities.append(value == arg)
        formula = z3.And(self.condition, *equalities)
        if self.variables and not self.deferred:
            formula = _project(z3.Exists(self.variables, formula), "qe" if bits else "qe2", budget)
        if bits:
            formula = z3.substitute(formula, *bits)
        return z3.And(*domains, formula) if domains else formula

    def lower(self, layout, state, after, budget):
        if self.deferred:
            # Quantify the original binders in order, without substitution.
            # This keeps every BMC frame independent, including Boolean locals.
            equalities = [_encode(arg) == value for arg, value in self.bindings(layout, state, after)]
            return z3.Exists(self.variables, z3.And(self.condition, *equalities))
        # A repeated argument, constant or expression imposes an equality. An
        # unconstrained successor remains free, even if it has no defining equation.
        mapping, tests, bound = {}, [self.condition], set(self.variables)
        has_bits = False
        for arg, value in self.bindings(layout, state, after):
            if z3.is_bool(arg):
                # Every occurrence must denote a bit, including havoc, repeated
                # arguments and both ends of a transition. Int slots stay free.
                has_bits = True
                tests.extend((value >= 0, value <= 1))
                value = value == 1
            if arg in bound and arg not in mapping:
                mapping[arg] = value
            else:
                tests.append(value == arg)
        body = z3.substitute(z3.And(*tests), *mapping.items())
        if len(mapping) == len(bound):
            return body
        free = symbols(body)
        local = [v for v in self.variables if v not in mapping and v in free]
        if not local:
            return body
        # Each occurrence of a transition gets its own witnesses. Eliminate
        # locals once so unrolling and ground trace replay cannot share them.
        # Direct QE handles small local blocks in Boolean control formulas
        # without recursively splitting all unrelated Boolean combinations.
        tactic = "qe" if has_bits else "qe_rec"
        return _project(z3.Exists(local, body), tactic, budget)


def _project(goal, tactic, budget):
    """Project one rule at a time, before building a large disjunction of images."""
    if not z3.is_quantifier(goal):
        return goal
    eliminate = z3.TryFor(z3.Then("simplify", "qe-light", tactic), budget.remaining_ms())
    try:
        result = eliminate(goal).as_expr()
    except z3.Z3Exception as exc:
        raise SearchStopped(f"local quantifier elimination failed ({tactic})") from exc
    if any(z3.is_quantifier(e) for e in nodes([result])):
        raise SearchStopped("incomplete elimination of quantified locals")
    budget.remaining_ms()
    return result


def _predicate(e, variables):
    return (z3.is_app(e) and z3.is_bool(e) and e.decl().kind() == z3.Z3_OP_UNINTERPRETED
            and e not in variables)


def _check_terms(terms, variables):
    for e in nodes(terms):
        if z3.is_quantifier(e) or z3.is_var(e):
            raise UnsupportedCHC("nested quantifiers")
        if not (z3.is_int(e) or z3.is_bool(e)):
            raise UnsupportedCHC("only Int and Bool terms are supported")
        kind = e.decl().kind()
        if kind == z3.Z3_OP_UNINTERPRETED and e not in variables:
            raise UnsupportedCHC("nested relation or uninterpreted function")
        if kind == z3.Z3_OP_MUL and sum(not z3.is_int_value(z3.simplify(x)) for x in e.children()) > 1:
            raise UnsupportedCHC("nonlinear multiplication")
        if kind in (z3.Z3_OP_MOD, z3.Z3_OP_IDIV):
            divisor = z3.simplify(e.arg(1))
            if not z3.is_int_value(divisor) or not divisor.as_long():
                raise UnsupportedCHC("div/mod requires a nonzero integer constant")
        if kind not in _OPERATORS:
            raise UnsupportedCHC(f"unsupported operator: {e.decl().name()}")


_OPERATORS = {getattr(z3, "Z3_OP_"+name) for name in (
    "UNINTERPRETED", "TRUE", "FALSE", "ANUM", "EQ", "DISTINCT", "ITE", "AND", "OR", "XOR",
    "NOT", "IMPLIES", "LE", "LT", "GE", "GT", "ADD", "SUB", "UMINUS", "MUL", "IDIV", "MOD")}


def _rule(number, expr, prefix):
    variables = []
    while z3.is_quantifier(expr) and expr.is_forall():
        local = [z3.Const(f"{prefix}{number}_{len(variables)+i}", expr.var_sort(i))
                 for i in reversed(range(expr.num_vars()))]
        if not all(z3.is_int(v) or z3.is_bool(v) for v in local):
            raise UnsupportedCHC("only integer or Boolean binders are supported")
        expr = z3.substitute_vars(expr.body(), *local)
        variables.extend(local)
    bound = set(variables)
    body, head = expr.children() if z3.is_implies(expr) else (z3.BoolVal(True), expr)
    if not z3.is_false(head) and not _predicate(head, bound):
        # A constraint head is a safety obligation. This also accepts (not fail).
        # Nested predicates in the negated constraint are rejected by _check_terms.
        violation = head.arg(0) if z3.is_not(head) else z3.Not(head)
        body, head = z3.And(body, violation), z3.BoolVal(False)
    source, tests = None, []
    for part in conjuncts(body):
        if _predicate(part, bound):
            if source is not None:
                raise UnsupportedCHC("nonlinear clause: multiple body relations")
            source = part
        else:
            tests.append(part)
    target = None if z3.is_false(head) else head
    args = [v for atom in (source, target) if atom is not None for v in atom.children()]
    _check_terms(tests+args, bound)
    return Rule(number, tuple(variables), source, target, z3.And(*tests))


def _normalize(rules):
    # A nullary predicate whose only use is the goal fail => false can be
    # interpreted as false. Keep it as a real location if an initial fact
    # can reach it directly, so that depth-zero violations remain representable.
    sinks = {}
    for q in rules:
        if (q.target is None and q.source is not None and not q.source.num_args()
                and z3.is_true(z3.simplify(q.condition))
                and sum(r.source is not None and r.source.eq(q.source) for r in rules) == 1
                and not any(r.source is None and r.target is not None and r.target.eq(q.source)
                            for r in rules)):
            sinks[q.source.decl()] = q.index
    normalized = []
    for r in rules:
        if r.index in sinks.values():
            continue
        if r.target is not None and r.target.decl() in sinks:
            r = Rule(r.index, r.variables, r.source, None, r.condition)
        if r.target is None and r.source is None:
            raise UnsupportedCHC("state-independent goal")
        normalized.append(r)
    if not any(r.kind == "bad" for r in normalized):
        raise UnsupportedCHC("missing safety query")
    return tuple(normalized), tuple(str(d.name()) for d in sinks)


def _layout(rules):
    # First occurrence in assertion order, source before target. Do not use
    # Z3 declaration IDs or a set iteration order in persistent certificates.
    relations = tuple(dict.fromkeys(atom.decl() for r in rules
                                    for atom in (r.source, r.target) if atom is not None))
    return Layout(relations, max(d.arity() for d in relations))


def check_equivalence(loop, rules, budget):
    """Prove both directions, keeping the step order used in error certificates."""
    layout = _layout(rules)
    images = {kind: [] for kind in ("init", "step", "bad")}
    for rule in rules:
        # The reference binds all native arguments with equalities, without
        # the compiler's substitution map or its frame construction.
        images[rule.kind].append(rule.reference(layout, loop.state, loop.next_state, budget))
    branches = loop.transition.children()
    if not z3.is_or(loop.transition) or len(branches) != len(images["step"]):
        raise ValueError("wrong number of transition branches")
    differences = []
    steps = (r for r in rules if r.kind == "step")
    for rule, raw, branch in zip(steps, images["step"], branches, strict=True):
        if rule.deferred:
            # Pointwise equality for all witnesses implies equality of their
            # existential images. Open only the expected, ordered binder.
            if not z3.is_and(branch) or branch.num_args() != 2:
                raise ValueError("invalid existential step")
            guard, block = branch.children()
            if (not z3.is_quantifier(block) or not block.is_exists()
                    or block.num_vars() != len(rule.variables)
                    or any(block.var_sort(i) != v.sort() for i, v in enumerate(rule.variables))):
                raise ValueError("invalid step witnesses")
            opened = z3.substitute_vars(block.body(), *reversed(rule.variables))
            branch = z3.And(guard, opened)
        differences.append(z3.Xor(raw, z3.And(loop.guard, branch)))
    checks = {
        "init": z3.Xor(z3.Or(*images["init"]), loop.precondition),
        "step": z3.Or(*differences),
        "bad": z3.Xor(z3.Or(*images["bad"]), z3.And(loop.exit_condition, z3.Not(loop.postcondition))),
    }
    for kind, difference in checks.items():
        solver = z3.Solver()
        solver.add(difference)
        if budget.check(solver, "verification") != z3.unsat:
            raise ValueError(f"CHC conversion changed {kind} semantics")
    return {kind: "unsat" for kind in checks}


@dataclass(frozen=True)
class Program:
    layout: Layout
    rules: tuple[Rule, ...]
    sinks: tuple[str, ...]
    loop: Loop
    checks: dict[str, str]

    @property
    def relation(self):
        if self.layout.tagged:
            return "__pc_state"
        return str(self.layout.relations[0].name())

    @property
    def sorts(self):
        if self.layout.tagged:
            return ("Int",) * len(self.loop.names)
        return self.layout.describe()[0]["sorts"]

    def describe(self):
        info = dict(relation=self.relation, arguments=self.loop.names, sorts=self.sorts,
                    error_sinks=self.sinks, existential_steps=sum(r.deferred for r in self.rules),
                    clauses={k: sum(r.kind == k for r in self.rules) for k in self.checks},
                    affine_updates=bool(self.loop.syntax.updates), equivalence=self.checks)
        if self.layout.tagged:
            info["locations"] = self.layout.describe()
            info["step_rules"] = [r.index for r in self.rules if r.kind == "step"]
        return info

    def check_trace(self, trace, budget=None):
        """Replay a concrete trace on unprojected rules with fresh witnesses per edge."""
        budget = budget or Budget(10000)
        check_trace(self.loop, trace, budget)
        if trace["schema"] != SCHEMA:
            # A compressed segment has already been checked symbolically on
            # the equivalent transition formula. Do not expand long traces.
            return

        def witness(rules, before, after=()):
            solver = z3.Solver()
            alternatives = []
            for rule in rules:
                pairs = rule.bindings(self.layout, before, after)
                alternatives.append(z3.And(rule.condition, *(_encode(arg) == v for arg, v in pairs)))
            solver.add(z3.Or(*alternatives))
            if budget.check(solver, "verification") != z3.sat:
                raise ValueError("no original CHC rule witnesses this trace")

        states = trace["states"]
        steps = [r for r in self.rules if r.kind == "step"]
        witness((r for r in self.rules if r.kind == "init"), states[0])
        for i, branch in enumerate(trace["branches"]):
            witness([steps[branch-1]], states[i], states[i+1])
        witness((r for r in self.rules if r.kind == "bad"), states[-1])

    def check_invariant(self, text, budget=None):
        """Replay the printed certificate on each Horn rule before local elimination."""
        budget = budget or Budget(10000)
        from .relation_model import PREFIX, decode
        if text.startswith(PREFIX):
            if not self.layout.tagged:
                raise ValueError("a relation model requires a tagged layout")
            slots = self.loop.state[1:]
            terms = decode(text, slots, len(self.layout.relations), budget)

            def at(atom):
                pc, *args = self.layout.vector(atom)
                return z3.substitute(terms[pc.as_long()], *zip(slots, map(_encode, args), strict=True))
        else:
            parser = InvariantParser(self.loop.names)
            inv = parser.boolean(parser.parse(text, "invariant"), self.loop.state)

            def at(atom):
                values = map(_encode, self.layout.vector(atom))
                return z3.substitute(inv, *zip(self.loop.state, values, strict=True))

        for rule in self.rules:
            solver = z3.Solver()
            solver.add(rule.condition)
            if rule.source is not None:
                solver.add(at(rule.source))
            if rule.target is not None:
                solver.add(z3.Not(at(rule.target)))
            if budget.check(solver, "verification") != z3.unsat:
                raise ValueError(f"invariant violates {rule.kind} rule {rule.index}")


def parse_chc(text: str, timeout_ms=10000, *, budget=None) -> Program:
    """Compile linear HORN assertions, with one shared budget for all checks."""
    budget = budget or Budget(timeout_ms)
    prefix = "__chc_local_"
    while prefix in text:
        prefix += "_"
    assertions = _assertions(text)
    rules = []
    for i, expr in enumerate(assertions, 1):
        budget.remaining_ms()
        rules.append(_rule(i, expr, prefix))
    rules, sinks = _normalize(rules)
    layout = _layout(rules)
    state = tuple(z3.Int(name) for name in layout.names)
    after = tuple(z3.Int(f"__next_{x}") for x in state)
    parts = {kind: [] for kind in ("init", "step", "bad")}
    positions = {decl: i for i, decl in enumerate(layout.relations)}
    edges = []
    for rule in rules:
        budget.remaining_ms()
        body = rule.lower(layout, state, after, budget)
        parts[rule.kind].append(body)
        edges.append((positions[rule.source.decl()] if rule.source is not None else None,
                      positions[rule.target.decl()] if rule.target is not None else None, body))
    loop = relational_loop(state, after, z3.Or(*parts["init"]), parts["step"], z3.Or(*parts["bad"]),
                           allow_existential_steps=True)
    checks = check_equivalence(loop, rules, budget)
    digest = hashlib.sha256(b"loopinv-chc-v1\0" + text.encode("utf-8")).hexdigest()
    # A shared register can hold different sorts at different locations.
    # Only attach unconditional bit metadata for a single untagged relation.
    bits = () if layout.tagged else tuple(i for i in range(layout.width)
                                          if layout.relations[0].domain(i).kind() == z3.Z3_BOOL_SORT)
    loop = replace(loop, source_digest=digest, bool_slots=bits, relation_edges=tuple(edges),
                   relation_arities=tuple(d.arity() for d in layout.relations))
    budget.remaining_ms()
    return Program(layout, rules, sinks, loop, checks)


def load_chc(path: Path, timeout_ms=10000, *, budget=None) -> Program:
    return parse_chc(Path(path).read_text(encoding="utf-8"), timeout_ms, budget=budget)
