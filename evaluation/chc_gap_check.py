"""Offline certificate analysis. No ICE-DT proof is exposed to a timed probe."""

from __future__ import annotations

import ast
import sys
from concurrent.futures import ProcessPoolExecutor
from functools import partial
from itertools import combinations
from multiprocessing import get_context

from . import chc_baseline as base, chc_gap as gap, pinned

FIELDS = ("sha256", "width", "bool_slots", "constant_count", "fixed_size", "unary_size",
          "entry_exact", "entry_blockers", "post_exact", "property_enabled", "comparisons", "distinct_tests", "kind",
          "normalized", "unary_conj", "fixed", "static", "octagon", "with_dt_tests", "fixed_rounds")


MIDPOINT_CASE = "6704775e67aa2909d3d7f76f1eaf1dbbc119710cea2ce85898c020d1499e9209"


def check_midpoint(program):
    """Replay a nonconvexity witness, in the tagged coordinates of this case only."""
    import z3
    from loopinv.chc import _encode
    from loopinv.ice import Budget
    budget = Budget(10000)
    start = (2, 3, 2, 0, 0)
    a = (0, 3, 2, 0, 0)
    b = (2, -1, -2, 0, 0)
    c = (1, 1, 0, 0, 0)
    if any(x + y != 2*z for x, y, z in zip(a, b, c, strict=True)):
        raise ValueError("invalid midpoint")
    rules = {rule.index: rule for rule in program.rules}
    for index, kind, before, after in ((4, "init", start, ()), (2, "step", start, a),
                                       (4, "init", b, ()), (6, "bad", c, ())):
        rule = rules[index]
        solver = z3.Solver()
        solver.add(rule.condition, *(_encode(arg) == value for arg, value in
                                      rule.bindings(program.layout, before, after)))
        if rule.kind != kind or budget.check(solver, "verification") != z3.sat:
            raise ValueError("unwitnessed endpoint or bad midpoint")


def entry_blockers(loop):
    """Unsupported operators actually occurring in this cohort's initial conditions."""
    import z3
    from loopinv.relational import nodes
    ops = set()
    for term in nodes([loop.precondition]):
        if z3.is_eq(term) and z3.is_bool(term.arg(0)):
            ops.add("bool-eq")
        if z3.is_app_of(term, z3.Z3_OP_MOD):
            ops.add("mod")
        if z3.is_app_of(term, z3.Z3_OP_IDIV):
            ops.add("div")
    return "+".join(sorted(ops))


def split_literals(names, proof):
    """Return both signed inequalities for every ICE-DT split, over mathematical Int."""
    from loopinv.ice import Predicate
    from loopinv.model import ExpressionParser
    parser = ExpressionParser(names)
    root = parser.parse(proof, "ICE-DT")
    comparisons = [node for node in ast.walk(root) if isinstance(node, ast.Compare)]

    def atom(node):
        (diff, operator), = parser.comparisons(node)
        if operator != "<=":
            raise ValueError("unexpected tree predicate")
        return Predicate(diff.coefficients, -diff.constant)

    tests = set(map(atom, comparisons))
    inverse = {Predicate(tuple(-v for v in t.coefficients), -t.bound-1) for t in tests}
    simple = None
    if isinstance(root, ast.Compare) or (isinstance(root, ast.UnaryOp) and
                                        isinstance(root.op, ast.Not) and isinstance(root.operand, ast.Compare)):
        simple = atom(root)
    return len(comparisons), len(tests), tests | inverse, simple


def houdini(program, atoms, timeout_ms=30000):
    """Find the strongest inductive conjunction of these atoms, or rule it out.

    Each surviving direction needs only its tightest bound in the SMT query.
    A counterexample removes all atoms false at a required state, including
    weaker bounds when applicable. A timeout never counts as an impossibility.
    """
    from loopinv import synthesis as syn
    from loopinv.ice import Budget, SearchStopped

    budget = Budget(timeout_ms)
    active = sorted(set(atoms))
    rounds = 0
    try:
        while True:
            budget.remaining_ms()
            tight = {}
            for pred in active:
                # Predicate ordering sorts bounds ascending for each direction.
                key = pred if pred.equality or pred.negated else pred.coefficients
                tight.setdefault(key, pred)
            current = tuple(tight.values())
            rounds += 1
            bad = syn.verify(program.loop, syn.obligations(program.loop, current), budget)
            if bad is None:
                text = " and ".join(a.display(program.loop.names) for a in current) or "True"
                program.check_invariant(text, budget)
                return "YES", rounds
            if bad.phase == "exit":
                return "NO", rounds
            point = bad.state if bad.phase == "initialization" else bad.next_state
            smaller = [a for a in active if a.holds(point)]
            if len(smaller) >= len(active):
                raise ValueError("non-progressing elimination")
            active = smaller
    except SearchStopped:
        return "UNKNOWN", rounds


def extended_atoms(loop):
    """Additional fixed sum directions, using only constants already in the loop."""
    from loopinv.ice import Predicate
    width = len(loop.names)
    for i, j in combinations(range(width), 2):
        for sign in (1, -1):
            direction = tuple(sign if k in (i, j) else 0 for k in range(width))
            for c in loop.constants:
                yield Predicate(direction, c)


def inspect_certificate(program, proof):
    from loopinv import synthesis as syn
    from loopinv.ice import Budget
    from loopinv.model import ExpressionParser
    from loopinv.relational import _hint

    program.check_invariant(proof)
    loop = program.loop
    parser = ExpressionParser(loop.names)
    _, e = _hint(loop.precondition, loop.state, parser)
    _, q = _hint(loop.postcondition, loop.state, parser)
    if (e and q) != loop.syntax.property_exact:
        raise ValueError("incorrect property gate")
    width = len(loop.names)
    n, distinct, signed, simple = split_literals(loop.names, proof)
    budget = Budget(30000)
    fixed = syn.fixed_predicates(loop, budget)
    if len(fixed) != 1 + width*(width+1)*len(loop.constants):
        raise ValueError("fixed pool changed")
    unary = gap.unary_predicates(loop, budget)
    if fixed[:len(unary)] != unary:
        raise ValueError("unary ablation changed more than the pairwise tail")
    row = dict(width=width, bool_slots=max(x["sorts"].count("Bool") for x in program.layout.describe()),
               constant_count=len(loop.constants), fixed_size=len(fixed), unary_size=len(unary),
               entry_exact=int(e), entry_blockers=entry_blockers(loop), post_exact=int(q), property_enabled=int(e and q),
               comparisons=n, distinct_tests=distinct, kind="tree", normalized="", fixed_rounds=0)
    if simple is not None and simple in fixed:
        normalized = simple.display(loop.names)
        program.check_invariant(normalized)
        positions = [i for i, v in enumerate(simple.coefficients) if v]
        kind = "unary" if len(positions) == 1 else "pair"
        if kind == "unary" and program.sorts[positions[0]] == "Bool":
            kind = "bool"
        if simple in unary:
            unary_conj = "YES"
        elif (len(positions) == 2 and all(program.sorts[i] == "Bool" for i in positions)
              and sorted(simple.coefficients[i] for i in positions) == [-1, 1] and simple.bound == -1):
            # For bits x-y <= -1 is equivalent to x <= 0 and -y <= -1.
            # Confirm both actual pool membership and validity as a new proof.
            from loopinv.ice import Predicate
            atoms = []
            for i in positions:
                sign = simple.coefficients[i]
                axis = tuple(sign * int(i == j) for j in range(width))
                atoms.append(Predicate(axis, 0 if sign == 1 else -1))
            if not all(a in unary for a in atoms):
                raise ValueError("missing Boolean bound")
            program.check_invariant(" and ".join(a.display(loop.names) for a in atoms))
            unary_conj = "YES"
        else:
            unary_conj, _ = houdini(program, unary)
        row.update(kind=kind, normalized=normalized, unary_conj=unary_conj, fixed="YES", static="YES",
                   octagon="YES", with_dt_tests="YES")
        return row

    # Only the remaining trees need a full conjunction search. Each YES
    # transfers to supersets. A NO always comes from a completed fixed point.
    syntax = loop.syntax
    static = set(fixed)
    static.update(syn.update_equalities(loop, budget))
    static.update(syn.guard_predicates(loop, budget))
    static.update(syn.branch_guard_predicates(loop, budget))
    for expressions in ((syntax.entry,), (syntax.exit,), syntax.conditions):
        static.update(syn.syntax_atoms(parser, expressions, budget))
    pools = [("fixed", fixed), ("static", static),
             ("octagon", static | set(extended_atoms(loop)))]
    pools.append(("with_dt_tests", pools[-1][1] | signed))
    solved = False
    for name, pool in pools:
        if solved:
            row[name] = "YES"
            continue
        result, rounds = houdini(program, pool)
        row[name] = result
        if name == "fixed":
            row["fixed_rounds"] = rounds
        solved = result == "YES"
    # A completed NO on the larger fixed pool rules out its unary subset.
    row["unary_conj"] = "NO" if row["fixed"] == "NO" else houdini(program, unary)[0]
    return row


def analyze_one(item, *, package):
    h, raw, proof, rows = item
    sys.path.insert(0, str(package.parent))
    try:
        from loopinv import chc
        from loopinv.ice import Budget
        if chc.__file__ != str(package / "chc.py"):
            raise RuntimeError("not the frozen checker")
        program = chc.parse_chc(raw.decode())
        if h == MIDPOINT_CASE:
            check_midpoint(program)
        for row in rows:
            if row["status"] == "PROVED":
                if row["mode"] == "post":
                    gap.check_post(program, Budget(10000))
                    # Can the existing printer also produce a replayable proof?
                    program.check_invariant(ast.unparse(program.loop.syntax.exit))
                else:
                    program.check_invariant(row["certificate"])
        return dict(sha256=h, **inspect_certificate(program, proof))
    finally:
        sys.path.pop(0)


def analyze(inputs, table, results, workers):
    tasks = [(h, inputs[h], table[h]["ice-dt"]["certificate"], results[h]) for h in sorted(inputs)]
    with pinned.package(commit=base.COMMIT, source_sha256=base.SOURCE) as package:
        fn = partial(analyze_one, package=package)
        with ProcessPoolExecutor(workers, mp_context=get_context("spawn")) as pool:
            return list(pool.map(fn, tasks))
