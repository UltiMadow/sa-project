"""Generate a loop with one integer coordinate replaced by an invertible shear."""

from __future__ import annotations

import argparse
import ast
import json
import keyword
from dataclasses import dataclass
from pathlib import Path

import z3

from .model import ExpressionParser, Linear, Loop, parse_loop, read_spec


FORMULAS = ("precondition", "guard", "transition", "postcondition")


@dataclass(frozen=True)
class Shear:
    target: str
    source: str
    coefficient: int
    renamed: str

    def names_after(self, names: tuple[str, ...]) -> tuple[str, ...]:
        if self.target == self.source or self.target not in names or self.source not in names:
            raise ValueError("Shear target and source must be distinct state variables")
        if type(self.coefficient) is not int or self.coefficient == 0:
            raise ValueError("Shear coefficient must be a nonzero integer")
        if (not isinstance(self.renamed, str) or not self.renamed.isascii() or not self.renamed.isidentifier()
                or keyword.iskeyword(self.renamed) or self.renamed.startswith("__")
                or self.renamed in names):
            raise ValueError("Shear requires a fresh ASCII identifier for the new coordinate")
        return tuple(self.renamed if name == self.target else name for name in names)


class InverseSubstitution(ast.NodeTransformer):
    def __init__(self, target: str, inverse: ast.expr) -> None:
        self.target = target
        self.inverse = inverse

    def visit_Name(self, node: ast.Name) -> ast.expr:
        return self.inverse if node.id == self.target else node


def rewrite_spec(spec: dict, names: tuple[str, ...], shear: Shear) -> dict:
    new_names = shear.names_after(names)
    parser = ExpressionParser(new_names)
    inverse = parser.variables[shear.renamed].add(
        parser.variables[shear.source].scale(-shear.coefficient))
    substitute = InverseSubstitution(shear.target, parser.parse(inverse.display(new_names), "inverse"))

    def rewrite(text: str) -> ast.expr:
        return substitute.visit(parser.parse(text, "loop expression"))

    result = dict(spec, variables=list(new_names))
    for field in ("pre", "guard", "post", "exit"):
        if field == "exit" and field not in spec:
            continue
        result[field] = ast.unparse(rewrite(spec[field]))

    branches = []
    for branch in spec["branches"]:
        old_updates = branch["updates"]
        update = {name: parser.linear(rewrite(old_updates.get(name, name))) for name in names}
        # Apply the forward transform to the entire post-state of this simultaneous update.
        update[shear.renamed] = update.pop(shear.target).add(
            update[shear.source].scale(shear.coefficient))
        rewritten = dict(branch, updates={
            name: update[name].display(new_names) for name in new_names
            if update[name] != parser.variables[name]
        })
        if "when" in branch:
            rewritten["when"] = ast.unparse(rewrite(branch["when"]))
        branches.append(rewritten)
    result["branches"] = branches
    return result


def verify_equivalence(original: Loop, variant: Loop, shear: Shear,
                       timeout_ms: int = 10000) -> dict[str, str]:
    if timeout_ms <= 0:
        raise ValueError("equivalence timeout must be positive")
    if variant.names != shear.names_after(original.names):
        raise ValueError("Variant variables do not match the shear")
    target = original.names.index(shear.target)
    source = original.names.index(shear.source)

    def inverse(state: tuple[z3.ArithRef, ...]) -> tuple[z3.ArithRef, ...]:
        translated = list(state)
        translated[target] -= shear.coefficient * state[source]
        return tuple(translated)

    substitutions = tuple(zip(original.state + original.next_state,
                              inverse(variant.state) + inverse(variant.next_state)))
    answers = {}
    fields = FORMULAS
    if original.explicit_exit is not None or variant.explicit_exit is not None:
        fields += ("exit_condition",)
    for field in fields:
        mapped = z3.substitute(getattr(original, field), *substitutions)
        solver = z3.Solver()
        solver.set(timeout=timeout_ms)
        solver.add(z3.Xor(mapped, getattr(variant, field)))
        answers[field] = str(solver.check())
    return answers


@dataclass(frozen=True)
class VerifiedVariant:
    spec: dict
    original: Loop
    variant: Loop
    checks: dict[str, str]


def generate_verified(spec: dict, shear: Shear, timeout_ms: int = 10000) -> VerifiedVariant:
    original = parse_loop(spec)
    rewritten_spec = rewrite_spec(spec, original.names, shear)
    variant = parse_loop(rewritten_spec)
    checks = verify_equivalence(original, variant, shear, timeout_ms)
    failures = [f"{name}={result}" for name, result in checks.items() if result != "unsat"]
    if failures:
        raise ValueError("Shear equivalence was not established: " + ", ".join(failures))
    return VerifiedVariant(rewritten_spec, original, variant, checks)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--target", required=True)
    parser.add_argument("--source", required=True)
    parser.add_argument("--coefficient", required=True, type=int)
    parser.add_argument("--new-name", required=True)
    parser.add_argument("--timeout-ms", type=int, default=10000,
                        help="Z3 timeout in milliseconds for each equivalence query")
    args = parser.parse_args()
    try:
        if args.input.resolve() == args.output.resolve():
            raise ValueError("Use a different path for the generated loop")
        if args.output.exists() and args.input.samefile(args.output):
            raise ValueError("Input and output refer to the same file")
        shear = Shear(args.target, args.source, args.coefficient, args.new_name)
        result = generate_verified(read_spec(args.input), shear, args.timeout_ms)
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(result.spec, indent=2) + "\n", encoding="utf-8")
    except (OSError, ValueError) as error:
        parser.exit(2, f"error: {error}\n")
    print(json.dumps({"variant": str(args.output), "equivalence": result.checks}))


if __name__ == "__main__":
    main()
