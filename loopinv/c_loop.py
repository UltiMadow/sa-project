"""Translate the supported loop statements of a Code2Inv C instance."""

from __future__ import annotations

import re
from dataclasses import dataclass

from pycparser import c_ast, c_parser, plyparser

from .model import ExpressionParser, Linear


class UnsupportedLoop(ValueError):
    """The input cannot be represented and checked in the JSON loop model."""


@dataclass(frozen=True)
class PathUpdate:
    conditions: tuple[str, ...]
    values: dict[str, Linear]


def unknown_choice(node: c_ast.Node) -> bool:
    return (isinstance(node, c_ast.FuncCall) and isinstance(node.name, c_ast.ID)
            and node.name.name == "unknown" and node.args is None)


class LoopBody:
    def __init__(self, names: tuple[str, ...], nondeterminism: bool) -> None:
        self.nondeterminism = nondeterminism
        self.names = names
        parser = ExpressionParser(names)
        self.initial = parser.variables
        self.zero = Linear(parser.zeros)

    def arithmetic(self, node: c_ast.Node, values: dict[str, Linear]) -> Linear:
        if isinstance(node, c_ast.ID) and node.name in values:
            return values[node.name]
        if isinstance(node, c_ast.Constant) and node.type == "int":
            text = node.value.lower()
            base = 16 if text.startswith("0x") else 8 if text.startswith("0") else 10
            try:
                return Linear(self.zero.coefficients, int(text, base))
            except ValueError as error:
                raise UnsupportedLoop("unsupported C integer literal") from error
        if isinstance(node, c_ast.UnaryOp) and node.op in ("+", "-"):
            term = self.arithmetic(node.expr, values)
            return term if node.op == "+" else term.scale(-1)
        if isinstance(node, c_ast.BinaryOp) and node.op in ("+", "-", "*"):
            left = self.arithmetic(node.left, values)
            right = self.arithmetic(node.right, values)
            if node.op == "+":
                return left.add(right)
            if node.op == "-":
                return left.add(right.scale(-1))
            if not any(left.coefficients):
                return right.scale(left.constant)
            if not any(right.coefficients):
                return left.scale(right.constant)
        raise UnsupportedLoop("loop uses an expression outside affine integer arithmetic")

    def condition(self, node: c_ast.Node, values: dict[str, Linear]) -> str:
        if isinstance(node, c_ast.UnaryOp) and node.op == "!":
            return f"not ({self.condition(node.expr, values)})"
        if isinstance(node, c_ast.BinaryOp):
            if node.op in ("&&", "||"):
                op = {"&&": "and", "||": "or"}[node.op]
                return (f"({self.condition(node.left, values)}) {op} "
                        f"({self.condition(node.right, values)})")
            if node.op in ("<", "<=", ">", ">=", "==", "!="):
                lhs = self.arithmetic(node.left, values).display(self.names)
                rhs = self.arithmetic(node.right, values).display(self.names)
                return f"({lhs}) {node.op} ({rhs})"
        return f"({self.arithmetic(node, values).display(self.names)}) != 0"

    def execute(self, statement: c_ast.Node | None, path: PathUpdate) -> list[PathUpdate]:
        if statement is None or isinstance(statement, c_ast.EmptyStatement):
            return [path]
        if isinstance(statement, c_ast.Compound):
            choices = [path]
            for item in statement.block_items or ():
                choices = [result for choice in choices for result in self.execute(item, choice)]
                if len(choices) > 64:
                    raise UnsupportedLoop("loop exceeds 64 conditional update paths")
            return choices
        if isinstance(statement, c_ast.If):
            if self.nondeterminism and unknown_choice(statement.cond):
                # Both successors inherit the enclosing path. Each call makes a fresh choice.
                return self.execute(statement.iftrue, path) + self.execute(statement.iffalse, path)
            test = self.condition(statement.cond, path.values)
            left = PathUpdate((*path.conditions, test), path.values)
            right = PathUpdate((*path.conditions, f"not ({test})"), path.values)
            return self.execute(statement.iftrue, left) + self.execute(statement.iffalse, right)
        if isinstance(statement, c_ast.Assignment) and isinstance(statement.lvalue, c_ast.ID):
            target = statement.lvalue.name
            if target in path.values and statement.op in ("=", "+=", "-="):
                value = self.arithmetic(statement.rvalue, path.values)
                if statement.op != "=":
                    sign = 1 if statement.op == "+=" else -1
                    value = path.values[target].add(value.scale(sign))
                return [PathUpdate(path.conditions, {**path.values, target: value})]
        if (isinstance(statement, c_ast.UnaryOp) and statement.op in ("p++", "++", "p--", "--")
                and isinstance(statement.expr, c_ast.ID) and statement.expr.name in path.values):
            target = statement.expr.name
            delta = 1 if statement.op.endswith("++") else -1
            value = path.values[target].add(Linear(self.zero.coefficients, delta))
            return [PathUpdate(path.conditions, {**path.values, target: value})]
        raise UnsupportedLoop(f"unsupported loop statement: {type(statement).__name__}")


def translate_body(source: str, names: tuple[str, ...], *,
                   nondeterminism: bool = True) -> tuple[str, list[dict], bool]:
    text = re.sub(r"/\*.*?\*/|//[^\n]*", "", source, flags=re.DOTALL)
    try:
        tree = c_parser.CParser().parse(text)
    except plyparser.ParseError as error:
        raise UnsupportedLoop("C source could not be parsed") from error
    main = next((node for node in tree.ext
                 if isinstance(node, c_ast.FuncDef) and node.decl.name == "main"), None)
    if main is None:
        raise UnsupportedLoop("no C main function")
    loops = [stmt for stmt in main.body.block_items or () if isinstance(stmt, c_ast.While)]
    if len(loops) != 1:
        raise UnsupportedLoop("requires one top-level while in main")

    compiler = LoopBody(names, nondeterminism)
    loop = loops[0]
    may_exit_anytime = nondeterminism and unknown_choice(loop.cond)
    guard = "True" if may_exit_anytime else compiler.condition(loop.cond, compiler.initial)
    branches = []
    for path in compiler.execute(loop.stmt, PathUpdate((), compiler.initial)):
        branch = {"updates": {name: path.values[name].display(names) for name in names
                              if path.values[name] != compiler.initial[name]}}
        if path.conditions:
            branch["when"] = " and ".join(f"({test})" for test in path.conditions)
        branches.append(branch)
    if len(branches) > 64:
        raise UnsupportedLoop("loop exceeds 64 conditional update paths")
    return guard, branches, may_exit_anytime
