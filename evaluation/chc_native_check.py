"""Recheck native relation models and measure dependencies of their conjuncts."""

from __future__ import annotations

import json
import sys
from collections import Counter
from functools import partial
from multiprocessing import get_context
from pathlib import Path

import z3

from . import chc_native_gap as run, chc_native_models as models, pinned

FEATURES = ("mixed", "guarded", "multi_int", "or", "wide")


def terms(program, text):
    """Read definitions in an isolated SMT namespace. Only allow define-fun."""
    from loopinv.chc import _TOKEN
    from loopinv.relational import conjuncts, symbols

    commands = []
    depth, head = 0, False
    for token in (m.group() for m in _TOKEN.finditer(text)):
        if token.startswith(";"):
            continue
        if head and token != "define-fun":
            raise ValueError("expected a function definition")
        if depth == 0 and token != "(":
            raise ValueError("invalid top-level model token")
        head = depth == 0
        depth += (token == "(") - (token == ")")
    if depth:
        raise ValueError("incomplete witness")

    params, decls = [], {}
    for i, decl in enumerate(program.layout.relations):
        args = [z3.Const(f"__arg_{i}_{j}", decl.domain(j)) for j in range(decl.arity())]
        params.append(args)
        decls.update({str(x): x for x in args})
        name = f"|{decl.name()}|"
        call = "(" + " ".join([name, *map(str, args)]) + ")" if args else name
        commands.append(f"(assert {call})")
    values = z3.parse_smt2_string(text + "\n" + "\n".join(commands), decls=decls)
    result = {}
    for decl, args, value in zip(program.layout.relations, params, values, strict=True):
        if symbols(value) - set(args):
            raise ValueError("foreign symbol in relation interpretation")
        clauses = [(clause, features(clause)) for clause in conjuncts(z3.simplify(value))]
        result[decl] = args, clauses
    return result


def guarded(expr):
    """One literal over a bit, disjoined with a comparison over integer arguments."""
    from loopinv.relational import symbols
    if not z3.is_or(expr) or expr.num_args() != 2:
        return False
    left, right = [x.arg(0) if z3.is_not(x) else x for x in expr.children()]
    for bit, comp in ((left, right), (right, left)):
        if not z3.is_const(bit) or not z3.is_bool(bit) or bit.decl().kind() != z3.Z3_OP_UNINTERPRETED:
            continue
        if (z3.is_app(comp) and comp.num_args() == 2 and z3.is_int(comp.arg(0))
                and symbols(comp) and all(z3.is_int(x) for x in symbols(comp))):
            return True
    return False


def features(expr):
    from loopinv.relational import nodes, symbols
    support = symbols(expr)
    integers = sum(z3.is_int(x) for x in support)
    result = set()
    if integers and integers != len(support):
        result.add("mixed")
        if guarded(expr):
            result.add("guarded")
    if integers >= 2:
        result.add("multi_int")
    if len(support) >= 3:
        result.add("wide")
    if any(z3.is_or(t) for t in nodes([expr])):
        result.add("or")
    return result


def first_failure(program, model, budget, drop=None):
    """Check init, step and goal on the original arguments with fresh local variables."""
    bodies = {decl: (args, z3.And(*[c for c, kinds in clauses if drop not in kinds]))
              for decl, (args, clauses) in model.items()}

    def at(atom):
        args, formula = bodies[atom.decl()]
        return z3.substitute(formula, *zip(args, atom.children(), strict=True))

    for rule in program.rules:
        solver = z3.Solver()
        solver.add(rule.condition)
        if rule.source is not None:
            solver.add(at(rule.source))
        if rule.target is not None:
            solver.add(z3.Not(at(rule.target)))
        if budget.check(solver, "verification") == z3.sat:
            return rule.kind
    return ""


def original_assertions(source, text):
    """Double check the export verbatim, including the interpretation of any sink.

    The source has already passed the CHC command whitelist, and the witness
    has passed terms(). Reparse just the assertions under the definitions.
    """
    from loopinv.chc import _TOKEN
    import re
    depth, assertions = 0, []
    for token in _TOKEN.finditer(source):
        if token.group() == "(":
            if not depth:
                start = token.start()
            depth += 1
        elif token.group() == ")":
            depth -= 1
            cmd = source[start:token.end()] if not depth else ""
            if cmd and re.match(r"\(\s*assert\b", cmd):
                assertions.append(cmd)
    if not assertions:
        raise ValueError("missing original assertions")
    try:
        forms = z3.parse_smt2_string(text + "\n" + "\n".join(assertions))
    except z3.Z3Exception:
        return "unparsed"
    if len(forms) != len(assertions):
        raise ValueError("incomplete replay")
    for i, formula in enumerate(forms, 1):
        solver = z3.Solver()
        solver.set(timeout=3000)
        solver.add(z3.Not(formula))
        status = solver.check()
        if status != z3.unsat:
            return f"{status}@{i}"
    return "pass"


def examine(program, text, source=None):
    from loopinv.ice import Budget, SearchStopped
    try:
        model = terms(program, text)
    except (ValueError, z3.Z3Exception) as exc:
        return dict(status="PARSE", reason=str(exc)[:140])
    try:
        original = original_assertions(source, text) if source else "untested"
        failed = first_failure(program, model, Budget(30000))
        if failed:
            return dict(status="REJECTED", reason=failed, original=original)
        clauses = [kinds for _, items in model.values() for _, kinds in items]
        result = dict(status="CHECKED", original=original, clauses=len(clauses),
                      nontrivial=sum(bool(items) and not z3.is_false(items[0][0])
                                     for _, items in model.values()))
        for key in FEATURES:
            count = sum(key in kinds for kinds in clauses)
            result[key] = count
            if count:
                try:
                    result["drop_"+key] = first_failure(program, model, Budget(10000), key) or "pass"
                except SearchStopped:
                    result["drop_"+key] = "unknown"
        return result
    except SearchStopped:
        return dict(status="UNKNOWN")


def load_models(root, gap):
    cfg, *rows = map(json.loads, (root/"models.jsonl").read_text().splitlines())
    if (cfg != models.config(cfg["workers"])
            or [(r["sha256"], r["method"]) for r in rows] != models.jobs(gap)):
        raise ValueError("unpaired native exports")
    data = {h: {} for h in gap}
    for row in rows:
        if (row["status"] == "EXPORTED") != bool(row.get("model")):
            raise ValueError("missing native witness")
        data[row["sha256"]][row["method"]] = row
    return data


def hints(program):
    """Reconstruct the symbolic entry × exit domain before any ICE examples."""
    from loopinv.ice import Budget
    from loopinv.model import ExpressionParser
    from loopinv.relational import nodes
    from loopinv.synthesis import syntax_atoms
    loop = program.loop
    syntax = loop.syntax
    parser, budget = ExpressionParser(loop.names), Budget(30000)
    entry = set(syntax_atoms(parser, (syntax.entry,), budget))
    post = set(syntax_atoms(parser, (syntax.exit,), budget))
    shared = len(entry & post)
    return dict(entry_exact=syntax.entry_exact, post_exact=syntax.post_exact, entry_atoms=len(entry),
                post_atoms=len(post), guard_atoms=len(syntax_atoms(parser, syntax.conditions, budget)),
                bool_eq=any(z3.is_eq(t) and z3.is_bool(t.arg(0)) for t in nodes([loop.precondition])),
                symbolic_pairs=len(entry)*len(post) - shared*(shared+1)//2)


def check_one(item, *, package):
    h, raw, native, probes = item
    sys.path.insert(0, str(package.parent))
    try:
        from loopinv import chc, ice
        from .chc_native_language import check_depth
        if Path(chc.__file__).parent != package:
            raise RuntimeError("wrong checker snapshot")
        program = chc.parse_chc(raw.decode(), timeout_ms=30000)
        for row in probes:
            if row.get("certificate"):
                program.check_invariant(row["certificate"], ice.Budget(30000))
            if row["status"] == "INDUCTIVE":
                check_depth(program.loop, row["depth"], ice.Budget(30000))
        result = {}
        for m, row in native.items():
            result[m] = (examine(program, row["model"], raw.decode()) if row["status"] == "EXPORTED"
                         else dict(status=row["status"]))
        return h, (result, hints(program))
    except Exception as exc:
        raise ValueError(f"replay failed for {h}") from exc
    finally:
        sys.path.pop(0)


def replay(root, gap, probes, workers):
    inputs = run.inputs_for(gap)
    native = load_models(root, gap)
    tasks = [(h, inputs[h], native[h], [a[h] for a in probes.values()]) for h in sorted(gap)]
    with pinned.package(commit=run.COMMIT, source_sha256=run.SOURCE) as pkg:
        # A reused Z3 context can simplify the same witness differently after
        # unrelated jobs. Keep syntactic counts independent of worker scheduling.
        with get_context("spawn").Pool(workers, maxtasksperchild=1) as pool:
            result = dict(pool.map(partial(check_one, package=pkg), tasks, chunksize=1))
    native = {h: pair[0] for h, pair in result.items()}
    print(Counter((m, row["status"]) for group in native.values() for m, row in group.items()))
    return native, {h: pair[1] for h, pair in result.items()}
