"""Build a Loop from exact integer relations, without inventing missing assignments."""

from __future__ import annotations

import ast
from collections.abc import Iterable

import z3

from .model import ExpressionParser, Loop, LoopSyntax


def nodes(roots):
    """Visit an SMT DAG once, including quantifier bodies."""
    todo, seen = list(roots), set()
    while todo:
        expr = todo.pop()
        if expr.get_id() not in seen:
            seen.add(expr.get_id())
            yield expr
            if z3.is_quantifier(expr):
                todo.append(expr.body())
            elif z3.is_app(expr):
                todo.extend(expr.children())


def conjuncts(expr):
    if z3.is_and(expr):
        for arg in expr.children():
            yield from conjuncts(arg)
    elif not z3.is_true(expr):
        yield expr


def symbols(expr):
    return {e for e in nodes([expr]) if z3.is_app(e) and e.decl().kind() == z3.Z3_OP_UNINTERPRETED}


def _syntax(expr, variables, *, congruences=False, memoize=False):
    """Serialize one expression with a fixed symbol set and Z3 context.

    Only the certificate path opts in. The live root keeps Z3 IDs valid for
    this traversal. Return a tree even when the input is a shared DAG.
    """
    if not memoize:
        return _build_syntax(expr, variables, congruences, None)
    return _cached_node(expr, variables, congruences, {})


def _cached_node(expr, variables, congruences, cache):
    key = expr.get_id(), congruences
    if key in cache:
        # ast.unparse tracks precedence by node identity. Reusing the same
        # Python node in different operands can change printed parentheses.
        return _copy_syntax(cache[key])
    cache[key] = _build_syntax(expr, variables, congruences, cache)
    return cache[key]


def _copy_syntax(value):
    """Clone the location-free AST made here without revisiting Z3."""
    if isinstance(value, ast.AST):
        return type(value)(*(_copy_syntax(v) for _,v in ast.iter_fields(value)))
    if isinstance(value, list):
        return [_copy_syntax(v) for v in value]
    return value


def _build_syntax(expr, variables, congruences, cache):
    if z3.is_true(expr) or z3.is_false(expr):
        return ast.Constant(z3.is_true(expr))
    if z3.is_int_value(expr):
        return ast.Constant(expr.as_long())
    if expr in variables:
        return ast.Name(str(expr), ast.Load())
    convert = _build_syntax if cache is None else _cached_node
    if congruences and z3.is_eq(expr):
        # QE can print the integer residue on either side. The independent
        # invariant reader only accepts (affine % positive_modulus) == residue.
        term, value = expr.children()
        if z3.is_int_value(term):
            term, value = value, term
        if (z3.is_app_of(term, z3.Z3_OP_MOD) and z3.is_int_value(value)
                and z3.is_int_value(term.arg(1)) and term.arg(1).as_long() >= 2
                and 0 <= value.as_long() < term.arg(1).as_long()):
            lhs = ast.BinOp(convert(term.arg(0), variables, False, cache), ast.Mod(), ast.Constant(term.arg(1).as_long()))
            return ast.Compare(lhs, [ast.Eq()], [ast.Constant(value.as_long())])
    args = [convert(e, variables, congruences, cache) for e in expr.children()]
    if z3.is_not(expr):
        return ast.UnaryOp(ast.Not(), args[0])
    if z3.is_and(expr) or z3.is_or(expr):
        if len(args) == 1:
            return args[0]
        return ast.BoolOp(ast.And() if z3.is_and(expr) else ast.Or(), args)
    if z3.is_app_of(expr, z3.Z3_OP_UMINUS):
        return ast.UnaryOp(ast.USub(), args[0])
    for kind, op in ((z3.Z3_OP_ADD, ast.Add), (z3.Z3_OP_SUB, ast.Sub), (z3.Z3_OP_MUL, ast.Mult)):
        if z3.is_app_of(expr, kind):
            result = args[0]
            for arg in args[1:]:
                result = ast.BinOp(result, op(), arg)
            return result
    if len(args) == 2 and z3.is_int(expr.arg(0)):
        comparisons = {z3.Z3_OP_EQ: ast.Eq, z3.Z3_OP_DISTINCT: ast.NotEq, z3.Z3_OP_LE: ast.LtE,
                       z3.Z3_OP_LT: ast.Lt, z3.Z3_OP_GE: ast.GtE, z3.Z3_OP_GT: ast.Gt}
        if expr.decl().kind() in comparisons:
            return ast.Compare(args[0], [comparisons[expr.decl().kind()]()], [args[1]])
    raise ValueError("no affine syntax for this SMT term")


def _hint(expr, state, parser):
    try:
        hint = _syntax(expr, set(state))
        parser.boolean(hint, state)
        return hint, True
    except ValueError:
        # Never print or try a partial approximation as a whole-formula hypothesis.
        return ast.Constant(True), False


def partial_comparisons(roots, state, parser, budget, limit=128):
    """Recover individual affine comparisons, never a replacement for a formula.

    Visit both sides of Boolean equivalences and nested logic. Unsupported
    arithmetic and quantified witnesses are skipped. A comparison occurring
    in either polarity of an equivalence may be useful in both orientations.
    """
    variables = set(state)
    seen, result = set(), []
    todo = [(expr, False) for expr in reversed(roots)]
    while todo and len(result) < limit:
        budget.remaining_ms()
        node, negative = todo.pop()
        key = node.get_id(), negative
        if key in seen or not z3.is_app(node):
            continue
        seen.add(key)
        if z3.is_not(node):
            todo.append((node.arg(0), not negative))
        elif (z3.is_eq(node) or z3.is_distinct(node)) and z3.is_bool(node.arg(0)):
            for child in reversed(node.children()):
                todo.extend(((child, True), (child, False)))
        elif z3.is_bool(node) and node.num_args() == 2 and z3.is_int(node.arg(0)):
            try:
                hint = _syntax(node, variables)
                if negative:
                    hint = ast.UnaryOp(ast.Not(), hint)
                parser.boolean(hint, state)
                result.append(hint)
            except ValueError:
                # Keep walking so that a condition inside an unsupported ITE
                # can contribute a candidate without exposing a local binder.
                todo.extend((child, False) for child in reversed(node.children()))
        else:
            todo.extend((child, negative) for child in reversed(node.children()))
    return tuple(result)


def _updates(equations, state, after, parser):
    """All or nothing. Accelerators assume a complete parallel assignment per branch."""
    if len(equations) != len(after):
        return ()
    rhs, next_vars = {}, set(after)
    for eq in equations:
        if not z3.is_eq(eq):
            return ()
        x, y = eq.children()
        if y in next_vars:
            x, y = y, x
        if x not in next_vars or x in rhs or not symbols(y) <= state:
            return ()
        try:
            rhs[x] = parser.linear(_syntax(y, state))
        except ValueError:
            return ()
    return tuple(rhs[v] for v in after)


def relational_loop(state, after, initial, steps: Iterable[z3.BoolRef], bad, *,
                    allow_existential_steps=False) -> Loop:
    """Steps are a union of relations. Bad may hold even when a transition is enabled."""
    state, after, steps = tuple(state), tuple(after), tuple(steps)
    here, later = set(state), set(after)
    if (not state or len(state) != len(after) or len(here | later) != 2*len(state)
            or any(not z3.is_int(x) or not z3.is_const(x) or z3.is_int_value(x) for x in state+after)):
        raise ValueError("expected distinct integer state and successor variables")
    names = tuple(map(str, state))
    parser = ExpressionParser(names)

    def validate(expr, allowed, *, allow_exists=False, collect=False):
        # One DAG walk checks scope, records constants and classifies a step
        # conjunct. Opening an existential never exports its witnesses.
        if allow_exists and z3.is_quantifier(expr) and expr.is_exists():
            # Opening the block keeps the free-symbol validation below strict.
            locals_ = [z3.FreshConst(expr.var_sort(i)) for i in reversed(range(expr.num_vars()))]
            allowed = allowed.union(locals_)
            expr = z3.substitute_vars(expr.body(), *locals_)
        if not z3.is_bool(expr):
            raise ValueError("unbound variable or non-groundable relation")
        has_next = False
        for e in nodes([expr]):
            if not z3.is_app(e):
                raise ValueError("unbound variable or non-groundable relation")
            if e.decl().kind() == z3.Z3_OP_UNINTERPRETED:
                if e not in allowed:
                    raise ValueError("unbound variable or non-groundable relation")
                has_next |= e in later
            elif collect and z3.is_int_value(e):
                n = e.as_long()
                parser.constants.update((n, -n))
        return has_next

    validate(initial, here)
    validate(bad, here)
    initial, post = z3.simplify(initial), z3.simplify(z3.Not(bad))
    entry_hint, p_ok = _hint(initial, state, parser)
    post_hint, q_ok = _hint(post, state, parser)
    conditions = [ast.Constant(True), ast.Constant(True)]
    transitions, updates, missed = [], [], []
    allowed = here | later
    classification = {}
    for step in steps:
        if z3.is_quantifier(step):
            validate(step, allowed, allow_exists=allow_existential_steps, collect=True)
            conditions.append(ast.Constant(True))
            transitions.append(z3.And(True, step))
            updates.append(())
            continue
        guards, constraints = [], []
        for term in conjuncts(step):
            key = term.get_id()  # step roots retain all conjuncts until we finish
            if key not in classification:
                classification[key] = validate(term, allowed, collect=True)
            (constraints if classification[key] else guards).append(term)
        guard = z3.And(*guards) if guards else z3.BoolVal(True)
        hint, ok = _hint(guard, state, parser)
        conditions.append(hint)
        if not ok:
            missed.append(guard)
        # Do not simplify away the outer Or or And. Branch numbers are certificate data.
        transitions.append(z3.And(guard, *constraints))
        updates.append(_updates(constraints, here, after, parser))
    complete = tuple(updates) if all(updates) else ()
    deltas = None
    if complete and all(v.coefficients == parser.variables[n].coefficients
                        for branch in complete for n, v in zip(names, branch)):
        deltas = tuple(tuple(v.constant for v in branch) for branch in complete)
    for e in nodes([initial, post]):
        if z3.is_int_value(e):
            parser.constants.update((e.as_long(), -e.as_long()))
    syntax = LoopSyntax(entry_hint, post_hint, tuple(conditions), complete, p_ok, q_ok, tuple(missed))
    return Loop(names, state, after, initial, z3.BoolVal(True), z3.Or(*transitions), post,
                (), deltas, tuple(sorted(parser.constants)), syntax, z3.BoolVal(True))
