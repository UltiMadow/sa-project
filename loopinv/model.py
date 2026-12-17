"""Load a single loop over mathematical integers and encode its transition."""

from __future__ import annotations

import ast
import json
import keyword
from dataclasses import dataclass
from pathlib import Path
from typing import Iterator, Sequence

import z3


@dataclass(frozen=True)
class Linear:
    coefficients: tuple[int, ...]
    constant: int = 0

    def scale(self, factor: int) -> Linear:
        return Linear(tuple(factor * value for value in self.coefficients), factor * self.constant)

    def add(self, other: Linear) -> Linear:
        terms = tuple(left + right for left, right in zip(self.coefficients, other.coefficients))
        return Linear(terms, self.constant + other.constant)

    def display(self, names: tuple[str, ...]) -> str:
        terms = [(coefficient, name) for coefficient, name in zip(self.coefficients, names)
                 if coefficient]
        if self.constant:
            terms.append((self.constant, ""))
        result = []
        for coefficient, name in terms:
            magnitude = abs(coefficient)
            text = (name if magnitude == 1 else f"{magnitude}*{name}") if name else str(magnitude)
            if not result:
                result.append(text if coefficient > 0 else "-" + text)
            else:
                result.append((" + " if coefficient > 0 else " - ") + text)
        return "".join(result) or "0"

    def encode(self, values: Sequence[z3.ArithRef]) -> z3.ArithRef:
        terms = [coefficient * value for coefficient, value in zip(self.coefficients, values)
                 if coefficient]
        return z3.Sum(terms + [z3.IntVal(self.constant)])


@dataclass(frozen=True)
class LoopSyntax:
    entry: ast.expr
    exit: ast.expr
    conditions: tuple[ast.expr, ...]
    updates: tuple[tuple[Linear, ...], ...] = ()
    entry_exact: bool = True
    post_exact: bool = True
    missed_guards: tuple[z3.BoolRef, ...] = ()

    @property
    def property_exact(self) -> bool:
        """Both whole formulas are available for the combined hypothesis."""
        return self.entry_exact and self.post_exact


@dataclass(frozen=True)
class Loop:
    names: tuple[str, ...]
    state: tuple[z3.ArithRef, ...]
    next_state: tuple[z3.ArithRef, ...]
    precondition: z3.BoolRef
    guard: z3.BoolRef
    transition: z3.BoolRef
    postcondition: z3.BoolRef
    guard_bounds: tuple[Linear, ...]
    deltas: tuple[tuple[int, ...], ...] | None
    constants: tuple[int, ...]
    syntax: LoopSyntax | None = None
    explicit_exit: z3.BoolRef | None = None
    source_digest: str | None = None
    bool_slots: tuple[int, ...] = ()
    # Normalized CHC edges. None denotes a fact source or a safety goal.
    relation_arities: tuple[int, ...] = ()
    relation_edges: tuple[tuple[int | None, int | None, z3.BoolRef], ...] = ()

    @property
    def exit_condition(self) -> z3.BoolRef:
        return self.explicit_exit if self.explicit_exit is not None else z3.Not(self.guard)


class ExpressionParser:
    def __init__(self, names: tuple[str, ...]) -> None:
        self.variables = {
            name: Linear(tuple(int(index == position) for index in range(len(names))))
            for position, name in enumerate(names)
        }
        self.zeros = (0,) * len(names)
        self.constants = {0, 1, -1}

    def parse(self, text: str, field: str) -> ast.expr:
        if not isinstance(text, str):
            raise ValueError(f"{field} must be an expression string")
        try:
            return ast.parse(text.strip(), mode="eval").body
        except SyntaxError as error:
            raise ValueError(f"{field}: {error.msg}") from error

    def linear(self, node: ast.expr) -> Linear:
        match node:
            case ast.Constant(value=value) if type(value) is int:
                self.constants.update((value, -value))
                return Linear(self.zeros, value)
            case ast.Name(id=name) if name in self.variables:
                return self.variables[name]
            case ast.UnaryOp(op=ast.USub(), operand=value):
                return self.linear(value).scale(-1)
            case ast.UnaryOp(op=ast.UAdd(), operand=value):
                return self.linear(value)
            case ast.BinOp(left=left, op=ast.Add(), right=right):
                return self.linear(left).add(self.linear(right))
            case ast.BinOp(left=left, op=ast.Sub(), right=right):
                return self.linear(left).add(self.linear(right).scale(-1))
            case ast.BinOp(left=left, op=ast.Mult(), right=right):
                lhs, rhs = self.linear(left), self.linear(right)
                if not any(lhs.coefficients):
                    return rhs.scale(lhs.constant)
                if not any(rhs.coefficients):
                    return lhs.scale(rhs.constant)
        raise ValueError(f"Expected an affine integer expression: {ast.unparse(node)}")

    def comparison_term(self, node, state):
        return self.linear(node).encode(state)

    def boolean(self, node: ast.expr, state: tuple[z3.ArithRef, ...]) -> z3.BoolRef:
        match node:
            case ast.Constant(value=value) if type(value) is bool:
                return z3.BoolVal(value)
            case ast.BoolOp(op=ast.And(), values=values):
                return z3.And(*(self.boolean(value, state) for value in values))
            case ast.BoolOp(op=ast.Or(), values=values):
                return z3.Or(*(self.boolean(value, state) for value in values))
            case ast.UnaryOp(op=ast.Not(), operand=value):
                return z3.Not(self.boolean(value, state))
            case ast.Compare(left=left, ops=ops, comparators=right):
                terms = [self.comparison_term(term, state) for term in (left, *right)]
                comparisons = {
                    ast.Lt: z3.ArithRef.__lt__, ast.LtE: z3.ArithRef.__le__,
                    ast.Gt: z3.ArithRef.__gt__, ast.GtE: z3.ArithRef.__ge__,
                    ast.Eq: z3.ArithRef.__eq__, ast.NotEq: z3.ArithRef.__ne__,
                }
                for op in ops:
                    if type(op) not in comparisons:
                        raise ValueError(f"Unsupported comparison: {ast.unparse(node)}")
                return z3.And(*(comparisons[type(op)](a, b)
                                for a, op, b in zip(terms, ops, terms[1:])))
        raise ValueError(f"Expected a Boolean condition: {ast.unparse(node)}")

    def comparisons(self, node: ast.expr, negated: bool = False) -> Iterator[tuple[Linear, str]]:
        """Yield individual comparisons, normalized against zero, as candidate sources."""
        if isinstance(node, ast.BoolOp):
            for part in node.values:
                yield from self.comparisons(part, negated)
        elif isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.Not):
            yield from self.comparisons(node.operand, not negated)
        elif isinstance(node, ast.Compare):
            terms = [self.linear(term) for term in (node.left, *node.comparators)]
            for left, op, right in zip(terms, node.ops, terms[1:]):
                difference = left.add(right.scale(-1))
                if isinstance(op, (ast.Eq, ast.NotEq)):
                    yield difference, "==" if isinstance(op, ast.Eq) != negated else "!="
                    continue
                if isinstance(op, (ast.Gt, ast.GtE)) != negated:
                    difference = difference.scale(-1)
                if isinstance(op, (ast.Lt, ast.Gt)) != negated:
                    difference = difference.add(Linear(self.zeros, 1))
                yield difference, "<="

    def bounds(self, node: ast.expr) -> tuple[Linear, ...]:
        """Extract conjuncts of the form expression <= 0, using integer strictness."""
        if isinstance(node, ast.BoolOp) and isinstance(node.op, ast.And):
            return tuple(bound for part in node.values for bound in self.bounds(part))
        if not isinstance(node, ast.Compare):
            return ()
        bounds = []
        for difference, operator in self.comparisons(node):
            if operator != "!=":
                bounds.append(difference)
            if operator == "==":
                bounds.append(difference.scale(-1))
        return tuple(bounds)


class BranchParser(ExpressionParser):
    """Allow remainder terms in branch tests only. Keep affine hints separate."""

    def comparison_term(self, node, state):
        match node:
            case ast.BinOp(left=term, op=ast.Mod(), right=ast.Constant(value=m)) if type(m) is int and m >= 2:
                return self.linear(term).encode(state) % m
        return super().comparison_term(node, state)


def read_spec(path: Path) -> dict:
    data = json.loads(path.read_text(encoding="utf-8-sig"))
    if not isinstance(data, dict):
        raise ValueError("The input must be a JSON object")
    return data


def load_loop(path: Path) -> Loop:
    return parse_loop(read_spec(path))


def parse_loop(data: dict) -> Loop:
    raw_names = data.get("variables")
    if (not isinstance(raw_names, list) or not raw_names
            or any(not isinstance(name, str) or not name.isascii() or not name.isidentifier() or keyword.iskeyword(name)
                   or name.startswith("__") for name in raw_names)
            or len(set(raw_names)) != len(raw_names)):
        raise ValueError("variables must contain distinct ASCII identifiers without a __ prefix")
    names = tuple(raw_names)
    parser = ExpressionParser(names)
    state = tuple(z3.Int(name) for name in names)
    next_state = tuple(z3.Int(f"__next_{name}") for name in names)

    def expression(field: str) -> ast.expr:
        return parser.parse(data.get(field), field)

    entry_expression = expression("pre")
    precondition = parser.boolean(entry_expression, state)
    guard_expression = expression("guard")
    guard = parser.boolean(guard_expression, state)
    exit_expression = expression("post")
    postcondition = parser.boolean(exit_expression, state)
    branches = data.get("branches")
    if not isinstance(branches, list) or not branches:
        raise ValueError("branches must be a nonempty list")

    conditions = [guard_expression]
    explicit_exit = None
    if "exit" in data:
        exit_guard = expression("exit")
        explicit_exit = parser.boolean(exit_guard, state)
        conditions.append(exit_guard)
    transitions = []
    branch_updates = []
    all_deltas = []
    for number, branch in enumerate(branches, start=1):
        if not isinstance(branch, dict) or not isinstance(branch.get("updates"), dict):
            raise ValueError(f"branch {number}: updates must be an object")
        updates = branch["updates"]
        unexpected = updates.keys() - parser.variables.keys()
        if unexpected:
            raise ValueError(f"branch {number}: unknown updated variables {sorted(unexpected)}")
        condition = parser.parse(branch.get("when", "True"), f"branch {number} condition")
        modular = any(isinstance(n, ast.Mod) for n in ast.walk(condition))
        condition_parser = BranchParser(names) if modular else parser
        conditions.append(ast.Constant(True) if modular else condition)
        rhs = [
            parser.linear(parser.parse(updates[name], f"branch {number} update {name}"))
            if name in updates else parser.variables[name]
            for name in names
        ]
        branch_updates.append(tuple(rhs))
        equations = [after == value.encode(state) for after, value in zip(next_state, rhs)]
        transitions.append(z3.And(condition_parser.boolean(condition, state), *equations))
        if all(value.coefficients == parser.variables[name].coefficients
               for value, name in zip(rhs, names)):
            all_deltas.append(tuple(value.constant for value in rhs))

    return Loop(names, state, next_state, precondition, guard, z3.Or(*transitions),
                postcondition, parser.bounds(guard_expression),
                tuple(all_deltas) if len(all_deltas) == len(branches) else None,
                tuple(sorted(parser.constants)),
                LoopSyntax(entry_expression, exit_expression, tuple(conditions), tuple(branch_updates)), explicit_exit)
