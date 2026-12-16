"""Global congruence atoms and the restricted grammar of exported proofs."""

from __future__ import annotations

import ast
from dataclasses import dataclass
from typing import Sequence

import z3

from .model import ExpressionParser, Linear


def proof_solver(*, squares=False):
    """Keep the original VC, eliminate assignment equalities before expanding squares."""
    if not squares:
        return z3.Solver()
    normalize = z3.With("simplify", som=True, arith_lhs=True)
    return z3.Then("simplify", "solve-eqs", normalize, "smt").solver()


@dataclass(frozen=True)
class Congruence:
    coefficients: tuple[int, ...]
    modulus: int
    residue: int

    def __post_init__(self):
        if type(self.modulus) is not int or self.modulus < 2 or type(self.residue) is not int:
            raise ValueError("expected an integer residue and modulus >= 2")
        if not self.coefficients or any(type(v) is not int for v in self.coefficients):
            raise ValueError("expected integer coefficients")
        # Choose small signed representatives. In particular -x and x agree mod 2.
        m = self.modulus
        coeff = tuple(v % m if 2 * (v % m) <= m else v % m - m for v in self.coefficients)
        if not any(coeff):
            raise ValueError("constant congruence")
        object.__setattr__(self, "coefficients", coeff)
        object.__setattr__(self, "residue", self.residue % m)

    def encode(self, state: Sequence[z3.ArithRef]) -> z3.BoolRef:
        return Linear(self.coefficients).encode(state) % self.modulus == self.residue

    def holds(self, state: tuple[int, ...]) -> bool:
        return sum(a * x for a, x in zip(self.coefficients, state)) % self.modulus == self.residue

    def display(self, names: tuple[str, ...]) -> str:
        return f"({Linear(self.coefficients).display(names)}) % {self.modulus} == {self.residue}"


class InvariantParser(ExpressionParser):
    """Read generated atoms without admitting nonlinear expressions in loop inputs."""

    def boolean(self, node: ast.expr, state: tuple[z3.ArithRef, ...]) -> z3.BoolRef:
        match node:
            case ast.Compare(left=ast.BinOp(left=lhs, op=ast.Mod(), right=ast.Constant(value=m)),
                             ops=[ast.Eq()], comparators=[ast.Constant(value=r)]):
                if type(m) is not int or m < 2 or type(r) is not int or not 0 <= r < m:
                    raise ValueError("invalid modulus or residue in invariant")
                # Parse the printed formula literally, independently of Congruence.encode.
                return self.linear(lhs).encode(state) % m == r
            case ast.Compare(left=lhs, ops=[ast.Eq()], comparators=[ast.BinOp() as rhs]):
                # The only nonlinear certificate form is affine == c*(affine)**2.
                # Parse it independently of the trajectory generator.
                factor, square = Linear(self.zeros, 1), rhs
                if (isinstance(rhs.op, ast.Mult) and isinstance(rhs.right, ast.BinOp)
                        and isinstance(rhs.right.op, ast.Pow)):
                    factor, square = self.linear(rhs.left), rhs.right
                if isinstance(square.op, ast.Pow):
                    if (not isinstance(square.right, ast.Constant) or type(square.right.value) is not int
                            or square.right.value != 2 or any(factor.coefficients) or not factor.constant):
                        raise ValueError("expected a nonzero constant times an affine square")
                    value = self.linear(square.left).encode(state)
                    return self.linear(lhs).encode(state) == factor.constant*(value*value)
        return super().boolean(node, state)
