"""Import a reproducible, checked subset of the public Code2Inv C instances."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import subprocess
from dataclasses import dataclass
from pathlib import Path

import z3
from z3.z3util import get_vars

from .c_loop import UnsupportedLoop, translate_body
from .model import Loop, parse_loop
from .spacer import check_safety


SOURCE = Path("benchmarks/C_instances")
SEPARATOR = "SPLIT_HERE_asdfghjklzxcvbnmqwertyuiop"
CHECK_MS = 3000
BINARY = {
    z3.Z3_OP_LE: "<=", z3.Z3_OP_LT: "<", z3.Z3_OP_GE: ">=", z3.Z3_OP_GT: ">",
    z3.Z3_OP_EQ: "==", z3.Z3_OP_DISTINCT: "!=",
}
INFIX = {
    z3.Z3_OP_AND: "and", z3.Z3_OP_OR: "or", z3.Z3_OP_ADD: "+",
    z3.Z3_OP_SUB: "-", z3.Z3_OP_MUL: "*",
}


@dataclass(frozen=True)
class Reference:
    names: tuple[str, ...]
    after: tuple[z3.ArithRef, ...]
    pre: z3.BoolRef
    step: z3.BoolRef
    bad: z3.BoolRef


def project(formula: z3.BoolRef, visible: tuple[z3.ArithRef, ...]) -> z3.BoolRef:
    identifiers = {var.get_id() for var in visible}
    hidden = [var for var in get_vars(formula) if var.get_id() not in identifiers]
    return z3.Exists(hidden, formula) if hidden else formula


def read_reference(text: str) -> Reference:
    blocks = text.split(SEPARATOR)
    if len(blocks) != 5:
        raise UnsupportedLoop("unexpected Code2Inv verification-condition layout")
    declaration = re.search(r"\(\s*define-fun\s+inv-f\s*\((.*?)\)\s*Bool\s*$",
                            blocks[0], flags=re.DOTALL)
    if declaration is None:
        raise UnsupportedLoop("missing Code2Inv invariant signature")
    parameter = r"\(\s*([A-Za-z_][A-Za-z0-9_]*)\s+Int\s*\)"
    signature = declaration.group(1)
    names = tuple(re.findall(parameter, signature))
    if not names or re.sub(parameter, "", signature).strip():
        raise UnsupportedLoop("requires integer state variables")

    header = blocks[0] + "true" + blocks[1]
    now = tuple(z3.Int(name) for name in names)
    after = tuple(z3.Int(name + "!") for name in names)
    formulas = []
    for name, condition in zip(("pre-f", "trans-f", "post-f"), blocks[2:]):
        call = re.search(rf"\(\s*{name}(?:\s+[^\s()]+)*\s*\)", condition)
        if call is None:
            raise UnsupportedLoop(f"missing {name} call in verification conditions")
        formulas.append(z3.parse_smt2_string(header + "\n(assert " + call.group(0) + ")")[0])
    pre, step, post = formulas
    return Reference(names, after, project(pre, now), project(step, now + after),
                     project(z3.Not(post), now))


def render(expr: z3.ExprRef) -> str:
    if z3.is_int_value(expr):
        return str(expr.as_long())
    if z3.is_true(expr) or z3.is_false(expr):
        return "True" if z3.is_true(expr) else "False"
    if z3.is_app(expr):
        kind = expr.decl().kind()
        operands = expr.children()
        if kind == z3.Z3_OP_UNINTERPRETED and not operands:
            return str(expr)
        if kind in INFIX:
            separator = f" {INFIX[kind]} "
            return "(" + separator.join(render(child) for child in operands) + ")"
        if kind in BINARY and len(operands) == 2 and all(z3.is_int(arg) for arg in operands):
            return f"({render(operands[0])} {BINARY[kind]} {render(operands[1])})"
        if kind in (z3.Z3_OP_NOT, z3.Z3_OP_UMINUS):
            op = "not " if kind == z3.Z3_OP_NOT else "-"
            return f"({op}{render(operands[0])})"
    raise UnsupportedLoop("projected entry or exit condition is outside JSON integer syntax")


def eliminate(formula: z3.BoolRef) -> z3.ExprRef:
    if z3.is_quantifier(formula):
        formula = z3.TryFor(z3.Tactic("qe"), CHECK_MS)(formula).as_expr()
    return z3.simplify(formula)


def check_import(reference: Reference, loop: Loop, timeout_ms: int = CHECK_MS) -> dict[str, str]:
    if reference.names != loop.names:
        raise UnsupportedLoop("imported state variables differ from the verification conditions")
    upstream_step = z3.substitute(reference.step, *zip(reference.after, loop.next_state))
    changed = z3.Or(*(before != after for before, after in zip(loop.state, loop.next_state)))
    comparisons = {
        "entry": z3.Xor(reference.pre, loop.precondition),
        # An identity transition cannot violate preservation for any invariant.
        "nonstuttering_step": z3.And(changed, z3.Xor(upstream_step,
                                                    z3.And(loop.guard, loop.transition))),
        "bad_exit": z3.Xor(reference.bad, z3.And(loop.exit_condition, z3.Not(loop.postcondition))),
    }
    answers = {}
    for name, mismatch in comparisons.items():
        solver = z3.Solver()
        solver.set(timeout=timeout_ms)
        solver.add(mismatch)
        answers[name] = str(solver.check())
    return answers


def import_loop(source: str, verification_conditions: str, *,
                nondeterminism: bool = True,
                project_bad: bool = False) -> tuple[dict, Loop, dict[str, str]]:
    reference = read_reference(verification_conditions)
    guard, branches, any_exit = translate_body(source, reference.names, nondeterminism=nondeterminism)
    pre = render(eliminate(reference.pre))
    # Some LaM4Inv exits retain existential SSA variables under negation.
    projected = z3.simplify(z3.Not(eliminate(reference.bad))) if project_bad else None
    spec = {
        "variables": list(reference.names),
        "pre": pre,
        "guard": guard,
        "branches": branches,
        "post": render(projected if project_bad else eliminate(z3.Not(reference.bad))),
    }
    if any_exit:
        spec["exit"] = "True"
    loop = parse_loop(spec)
    results = check_import(reference, loop)
    failed = [f"{name}={answer}" for name, answer in results.items() if answer != "unsat"]
    if failed:
        raise UnsupportedLoop("verification conditions differ: " + ", ".join(failed))
    return spec, loop, results


def choose_shear(loop: Loop, spec: dict, *, allow_fallback: bool = False) -> tuple[str, str, str]:
    if len(loop.names) < 2:
        raise UnsupportedLoop("requires at least two integer state variables for a shear")
    changing = {name for branch in spec["branches"] for name in branch["updates"]}
    target = next((name for index, name in enumerate(loop.names)
                   if name in changing and any(guard.coefficients[index] for guard in loop.guard_bounds)),
                  None)
    if target is None and allow_fallback:
        target = next((name for name in loop.names if name in changing), None)
    if target is None:
        raise UnsupportedLoop("no changing variable in a linear guard bound")
    others = [name for name in loop.names if name != target]
    source = next((name for name in others if name in changing), others[0])
    fresh = "shear"
    while fresh in loop.names:
        fresh += "_"
    return target, source, fresh


def classify(loop: Loop) -> str:
    status = check_safety(loop, CHECK_MS).status
    return {"PROVED": "valid", "VIOLATED": "invalid", "UNKNOWN": "unclassified"}[status]


def revision(source: Path) -> str:
    marker = source / "source-revision.txt"
    if marker.is_file():
        sha = marker.read_text(encoding="utf-8").strip()
    else:
        git = subprocess.run(["git", "-C", str(source), "rev-parse", "HEAD"],
                             check=True, text=True, capture_output=True)
        sha = git.stdout.strip()
    if not re.fullmatch(r"[0-9a-f]{40}", sha):
        raise ValueError("expected a Code2Inv Git revision")
    return sha


@dataclass
class Imported:
    name: str
    spec: dict
    loop: Loop
    metadata: dict


def choose_cases(source: Path, count: int) -> tuple[list[Imported], list[dict]]:
    sources = [path for path in (source / SOURCE / "c").glob("*.c") if path.stem.isdigit()]
    vc_names = {path.name.removesuffix(".smt") for path in (source / SOURCE / "c_smt2").glob("*.c.smt")
                if path.name.removesuffix(".c.smt").isdigit()}
    if not sources or {path.name for path in sources} != vc_names:
        raise ValueError("Code2Inv source and verification-condition directories have unmatched files")
    sources.sort(key=lambda item: int(item.stem))
    goal_single = count // 2
    goal_branch = count - goal_single
    groups: dict[bool, list[Imported]] = {False: [], True: []}
    ledger = []
    seen = set()
    for path in sources:
        vc = source / SOURCE / "c_smt2" / f"{path.name}.smt"
        record = {"id": int(path.stem), "c": path.relative_to(source).as_posix(),
                  "vc": vc.relative_to(source).as_posix()}
        try:
            c_bytes = path.read_bytes()
            vc_bytes = vc.read_bytes()
            # Preserve the original Core selection used in the M1–M3 experiments.
            spec, loop, checks = import_loop(c_bytes.decode("utf-8"), vc_bytes.decode("utf-8"),
                                             nondeterminism=False)
            target, other, fresh = choose_shear(loop, spec)
            signature = json.dumps(spec, sort_keys=True)
            if signature in seen:
                raise UnsupportedLoop("duplicate translated loop")
            seen.add(signature)
        except (OSError, ValueError, z3.Z3Exception) as error:
            reason = str(error).splitlines()[0] or type(error).__name__
            ledger.append(dict(record, status="skipped", reason=reason))
            continue

        record.update(status="eligible", branches=len(spec["branches"]), checks=checks,
                      source_sha256=hashlib.sha256(c_bytes).hexdigest(),
                      vc_sha256=hashlib.sha256(vc_bytes).hexdigest(),
                      target=target, source=other, new_name=fresh)
        ledger.append(record)
        groups[record["branches"] > 1].append(Imported("code2inv_" + path.stem, spec, loop, record))
        if len(groups[False]) >= goal_single and len(groups[True]) >= goal_branch:
            break

    single, branch = groups[False], groups[True]
    chosen = single[:goal_single] + branch[:goal_branch]
    remaining = sorted(single[goal_single:] + branch[goal_branch:], key=lambda case: case.metadata["id"])
    chosen = sorted(chosen + remaining[:count - len(chosen)], key=lambda case: case.metadata["id"])
    if len(chosen) != count:
        raise ValueError(f"found {len(chosen)} supported Code2Inv loops, requested {count}")
    return chosen, ledger


def prepare(source: Path, output: Path, count: int) -> None:
    if not 10 <= count <= 20:
        raise ValueError("select between 10 and 20 programs")
    sha = revision(source)
    chosen, ledger = choose_cases(source, count)
    specs = output / "inputs"
    specs.mkdir(parents=True, exist_ok=True)
    cases = []
    for case in chosen:
        expected = classify(case.loop)
        case.metadata.update(status="selected", expected=expected)
        path = specs / f"{case.name}.json"
        path.write_text(json.dumps(case.spec, indent=2) + "\n", encoding="utf-8")
        cases.append({
            "name": case.name, "input": path.relative_to(output).as_posix(), "expected": expected,
            **{key: case.metadata[key] for key in ("target", "source", "new_name")},
        })
    (output / "pairs.json").write_text(
        json.dumps({"coefficients": [-3, -1, 1, 3], "cases": cases}, indent=2) + "\n", encoding="utf-8")
    (output / "selection.json").write_text(
        json.dumps({"revision": sha, "requested": count, "scan": ledger}, indent=2) + "\n", encoding="utf-8")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", required=True, type=Path, help="Code2Inv checkout or extracted source")
    parser.add_argument("--output-dir", default=Path("build/code2inv"), type=Path)
    parser.add_argument("--count", type=int, default=12)
    args = parser.parse_args()
    try:
        prepare(args.source, args.output_dir, args.count)
    except (OSError, ValueError, subprocess.CalledProcessError, z3.Z3Exception) as error:
        parser.exit(2, f"error: {error}\n")
    print(args.output_dir / "pairs.json")


if __name__ == "__main__":
    main()
