"""Four parameterized loop families with reference proofs or concrete error traces."""

from __future__ import annotations

import argparse
from pathlib import Path

import z3

from .congruence import InvariantParser, proof_solver
from .model import Loop, parse_loop
from .suites import COEFFICIENTS, case_for, dump


def verify_proof(loop: Loop, text: str | z3.BoolRef) -> dict[str, str]:
    """Recheck serialized ICE predicates or a parsed SMT-LIB loop invariant."""
    if isinstance(text, str):
        parser = InvariantParser(loop.names)
        expr = parser.parse(text, "invariant")
        now, later = (parser.boolean(expr, state) for state in (loop.state, loop.next_state))
    else:
        now = text
        later = z3.substitute(now, *zip(loop.state, loop.next_state))
    checks = {
        "initialization": z3.And(loop.precondition, z3.Not(now)),
        "preservation": z3.And(now, loop.guard, loop.transition, z3.Not(later)),
        "exit": z3.And(now, loop.exit_condition, z3.Not(loop.postcondition)),
    }
    answers = {}
    for phase, formula in checks.items():
        solver = proof_solver(squares=isinstance(text, str) and "**" in text)
        solver.set(timeout=10000)
        solver.add(formula)
        answers[phase] = str(solver.check())
        if answers[phase] != "unsat":
            reason = solver.reason_unknown() if answers[phase] == "unknown" else "counterexample"
            raise ValueError(f"failed {phase} check ({reason}) for {text}")
    return answers


def witness(loop: Loop, steps: int, *, error: bool) -> list[dict[str, int]]:
    """Find a feasible exit, and require a violated assertion for a negative case."""
    states = [tuple(z3.Int(f"__trace_{t}_{name}") for name in loop.names)
              for t in range(steps + 1)]
    solver = z3.Solver()
    solver.set(timeout=10000)
    solver.add(z3.substitute(loop.precondition, *zip(loop.state, states[0])))
    for before, after in zip(states, states[1:]):
        solver.add(z3.substitute(z3.And(loop.guard, loop.transition),
                                 *zip(loop.state + loop.next_state, before + after)))
    solver.add(z3.substitute(loop.exit_condition, *zip(loop.state, states[-1])))
    if error:
        solver.add(z3.substitute(z3.Not(loop.postcondition), *zip(loop.state, states[-1])))
    if solver.check() != z3.sat:
        raise ValueError(f"no expected execution of length {steps}")
    model = solver.model()
    return [dict(zip(loop.names, (model.eval(x, model_completion=True).as_long() for x in state)))
            for state in states]


def counted(variables: list[str], bodies: list[dict], post: str) -> dict:
    return {
        "variables": ["i", "n", *variables],
        "pre": "n >= 0 and i == 0 and " + " and ".join(f"{v} == 0" for v in variables),
        "guard": "i < n",
        "branches": [{"updates": {"i": "i + 1", **body}} for body in bodies],
        "post": post,
    }


def reset_loop(k: int) -> tuple[dict, str]:
    # The k unconstrained inputs can only be bounded after leaving the first iteration.
    names = [f"y{j}" for j in range(max(1, k))]
    pre = "x == 0" if k else "x == 0 and y0 <= 0"
    post = " and ".join(f"{name} <= 0" for name in names)
    spec = {"variables": ["x", *names], "pre": pre, "guard": "x < 2",
            "branches": [{"updates": {"x": "x + 1", **dict.fromkeys(names, "0")}}],
            "post": post}
    inv = " and ".join(f"(x == 0 or {name} <= 0)" for name in names) if k else post
    return spec, inv


def challenges():
    # No reference predicates or labels enter the synthesis input.
    for a, b in ((1, 2), (2, 3), (3, 5), (4, 7), (7, 9)):
        spec = counted(["y"], [{"y": f"y + {d}"} for d in (a, b)], f"y >= {a}*n")
        yield f"linear_{a}", spec, f"y >= {a}*i", 1
    yield "linear_bug", counted(["y"], [{"y": "y + 1"}, {"y": "y + 3"}], "y >= 2*n"), None, 1

    vectors = [
        ("x + y", 2, [(2, 0), (0, 2)]),
        ("x + y", 4, [(1, 3), (2, 2)]),
        ("2*x + y", 5, [(1, 3), (2, 1)]),
        ("x + y + z", 6, [(1, 2, 3), (2, 3, 1), (3, 1, 2)]),
        ("2*x - 3*y + z", 4, [(2, 1, 3), (3, 1, 1), (1, 0, 2)]),
        ("2*x + y", 5, [(1, 3), (2, 2)]),
    ]
    for j, (lhs, a, deltas) in enumerate(vectors):
        variables = list("xyz"[:len(deltas[0])])
        bodies = [{v: f"{v} + {d}" for v, d in zip(variables, row)} for row in deltas]
        spec = counted(variables, bodies, f"{lhs} == {a}*n")
        if j == 5:
            yield "multi_bug", spec, None, 1
        else:
            yield f"multi_{j + 1}", spec, f"i <= n and {lhs} == {a}*i", 1

    for k in range(5):
        spec, inv = reset_loop(k)
        yield f"disj_{k}", spec, inv, 2
    spec, _ = reset_loop(2)
    spec["branches"][0]["updates"]["y1"] = "1"
    yield "disj_bug", spec, None, 2

    for j, (a, b) in enumerate(((1, 2), (2, 3), (2, 5), (3, 4), (4, 7), (2, 3))):
        condition = "(mode == 0 or mode == 1)"
        relation = f"((mode != 0 or y == {a}*i) and (mode != 1 or y == {b}*i))"
        spec = {"variables": ["i", "n", "y", "mode"],
                "pre": f"n >= 0 and i == 0 and y == 0 and {condition}", "guard": "i < n",
                "branches": [{"when": f"mode == {m}", "updates": {"i": "i + 1", "y": f"y + {d}"}}
                             for m, d in enumerate((a, b if j != 5 else b + 1))],
                "post": f"(mode == 0 and y == {a}*n) or (mode == 1 and y == {b}*n)"}
        if j == 5:
            yield "mixed_bug", spec, None, 1
        else:
            yield f"mixed_{a}_{b}", spec, f"i <= n and {condition} and {relation}", 1


def prepare_challenge(output: Path) -> None:
    cases, certificates = [], {}
    for name, spec, invariant, steps in challenges():
        loop = parse_loop(spec)
        cases.append(case_for(name, spec, "valid" if invariant else "invalid"))
        cert = {"trace": witness(loop, steps, error=invariant is None)}
        if invariant:
            cert.update(invariant=invariant, checks=verify_proof(loop, invariant))
        certificates[name] = cert
    dump(output / "challenge.json", {"split": "challenge", "coefficients": COEFFICIENTS, "cases": cases})
    dump(output / "certificates.json", certificates)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", type=Path, default=Path("build/b1/suites"))
    prepare_challenge(parser.parse_args().output_dir)
