"""Incremental counterexample queries for a single reduced CHC graph."""

import z3

from .ice import SearchStopped

# Bound retained solver state independently of graph size. Overflow edges
# still get checked with a fresh solver and the same deadline.
MAX_SOLVERS = 16


class EdgeQueries:
    """One solver per hot edge and one known UNSAT obligation per edge.

    An edge is fixed during learning. Keep the actual ASTs alive, so structural
    equality never relies on hashes or potentially recycled AST identifiers.
    """

    def __init__(self, graph, stats):
        self.graph = graph
        self.stats = stats
        self.solvers = {}
        self.valid = {}
        self.later = {}
        self.true = z3.BoolVal(True)
        self.false = z3.BoolVal(False)
        stats.update(edge_checks=0, edge_hits=0, edge_reuses=0, edge_solvers=0,
                     edge_fresh=0, edge_sat=0)

    def _next(self, j, condition):
        if j is None or not self.graph.x:
            return condition
        old = self.later.get(j)
        if old is None or not old[0].eq(condition):
            after = z3.substitute(condition, *zip(self.graph.x, self.graph.y, strict=True))
            self.later[j] = condition, after
        return self.later[j][1]

    def check(self, key, body, inv, budget):
        i,j = key
        before = self.true if i is None else inv[i]
        dest = self.false if j is None else inv[j]
        old = self.valid.get(key)
        if old is not None and old[0].eq(body) and old[1].eq(before) and old[2].eq(dest):
            self.stats["edge_hits"] += 1
            return None

        budget.remaining_ms()
        pair = self.solvers.get(key)
        if pair is not None and pair[0].eq(body):
            solver = pair[1]
            self.stats["edge_reuses"] += 1
        else:
            solver = z3.SolverFor('QF_LIA')
            solver.add(body)
            if pair is not None or len(self.solvers) < MAX_SOLVERS:
                self.solvers[key] = body, solver
                self.stats["edge_solvers"] += 1
            else:
                self.stats["edge_fresh"] += 1

        solver.push()
        try:
            if i is not None:
                solver.add(before)
            if j is not None:
                solver.add(z3.Not(self._next(j,dest)))
            self.stats["edge_checks"] += 1
            answer = budget.check(solver,"verification")
            if answer == z3.sat:
                self.stats["edge_sat"] += 1
                return solver.model()
            if answer != z3.unsat:
                raise SearchStopped("inconclusive edge check")
            self.valid[key] = body, before, dest
            return None
        finally:
            solver.pop()
