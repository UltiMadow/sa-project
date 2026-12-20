"""Relation-local induction for linear CHCs. All proofs return to the original loop."""

from __future__ import annotations

import ast
from dataclasses import replace
from time import monotonic

import z3

from .chc import _project
from .congruence import InvariantParser
from .guarded import GuardedSearch, repair
from .ice import Budget, Predicate, SearchStopped
from .masks import viable_mask
from .relational import _syntax
from .synthesis import state_values

BACKWARD = "location induction verified all three conditions"
MASKS = "location masks verified all three conditions"
LOCAL_OR = "local disjunction search verified all three conditions"
MAX_PROPAGATIONS = 8
MAX_ROUNDS = 128


def rename(expr, before, after):
    return z3.substitute(expr, *zip(before, after, strict=True)) if before else expr


def project(expr, hidden, budget):
    """Eliminate only intermediate states. Never share a witness between steps."""
    budget.remaining_ms()
    if hidden:
        expr = _project(z3.Exists(hidden, expr), "qe", budget)
    return z3.simplify(expr)


def sat_model(formula, budget):
    solver = z3.Solver()
    solver.add(formula)
    return solver.model() if budget.check(solver, "verification") == z3.sat else None


class Graph:
    """Edge (i,j) uses x and x'. Facts use only x', goals use only x."""

    def __init__(self, loop):
        self.loop = loop
        self.tagged = len(loop.relation_arities) != 1 or loop.relation_arities[0] == 0
        self.x = loop.state[int(self.tagged):]
        self.y = loop.next_state[int(self.tagged):]
        self.live = dict(enumerate(loop.relation_arities))
        self.edges = {}
        self.removed = []
        for i, j, expr in loop.relation_edges:
            if self.tagged:
                expr = z3.substitute(expr, (loop.state[0], z3.IntVal(j if i is None else i)),
                                     (loop.next_state[0], z3.IntVal(j if j is not None else 0)))
            if i is None:
                expr = rename(expr, self.x, self.y)
            self.add(i, j, expr)

    def add(self, i, j, expr):
        key = (i, j)
        if key in self.edges:
            expr = z3.Or(self.edges[key], expr)
        self.edges[key] = z3.simplify(expr)

    def compress(self, budget):
        """Eliminate low-degree non-self-loop nodes by exact relational composition."""
        while self.live:
            budget.remaining_ms()
            candidates = []
            incoming, outgoing = {}, {}
            for (i, j), body in self.edges.items():
                incoming.setdefault(j, []).append((i, body))
                outgoing.setdefault(i, []).append((j, body))
            for v in self.live:
                if (v, v) not in self.edges:
                    cost = len(incoming.get(v, ())) * len(outgoing.get(v, ()))
                    if cost <= 4:
                        candidates.append((cost, v))
            if not candidates:
                break
            _, v = min(candidates)
            left, right = incoming.get(v, []), outgoing.get(v, [])
            self.removed.append((v, right))
            del self.live[v]
            for i, _ in left:
                del self.edges[i, v]
            for j, _ in right:
                del self.edges[v, j]
            mid = tuple(z3.FreshInt("mid") for _ in self.x)
            for i, before in left:
                for j, after in right:
                    path = z3.And(rename(before, self.y, mid), rename(after, self.x, mid))
                    self.add(i, j, project(path, mid, budget))

    def wp(self, edge, condition, budget):
        """All possible successors must satisfy the target interpretation."""
        if z3.is_true(condition):
            return condition
        bad = z3.And(edge, z3.Not(rename(condition, self.x, self.y)))
        return z3.Not(project(bad, self.y, budget))

    def backward(self, budget, stats):
        """Start at local safety goals, strengthening the failing source of each edge."""
        inv = {i: z3.simplify(z3.Not(self.edges.get((i, None), z3.BoolVal(False)))) for i in self.live}
        for _ in range(MAX_PROPAGATIONS):
            stats["backward_rounds"] += 1
            changed = False
            for (i, j), body in self.edges.items():
                if j is None and i is not None:
                    continue  # The local goal is already a conjunct.
                target = z3.BoolVal(False) if j is None else inv[j]
                if z3.is_true(target):
                    continue
                later = rename(target, self.x, self.y)
                before = z3.BoolVal(True) if i is None else inv[i]
                if sat_model(z3.And(before, body, z3.Not(later)), budget) is None:
                    continue
                if i is None:
                    return None
                inv[i] = z3.simplify(z3.And(inv[i], self.wp(body, target, budget)))
                changed = True
            if not changed:
                return inv
        return None

    def certificate(self, inv, budget, *, congruences=False, relation_model=False):
        """Restore removed locations in reverse order, then validate the printed text."""
        inv = dict(inv)
        for i, right in reversed(self.removed):
            goals = [z3.Not(body) if j is None else self.wp(body, inv[j], budget) for j, body in right]
            inv[i] = z3.simplify(z3.And(*goals)) if goals else z3.BoolVal(True)
        if relation_model:
            from .relation_model import encode, decode
            count = len(self.loop.relation_arities)
            text = encode(inv, count, budget)
            restored = decode(text, self.x, count, budget)
            # Check the serialized model on the original, uncompressed graph.
            if violation(Graph(self.loop), dict(enumerate(restored)), budget) is not None:
                raise SearchStopped("location candidate rejected")
            budget.remaining_ms()
            return text
        parts = []
        for i in sorted(inv):
            budget.remaining_ms()
            if z3.is_true(inv[i]):
                continue
            # Printing unfolds shared subterms. Limit the tree, not just the DAG.
            pending = [inv[i]]
            for _ in range(4000):
                if not pending:
                    break
                pending.extend(pending.pop().children())
            if pending:
                raise SearchStopped("large location formula")
            expr = ast.unparse(_syntax(inv[i], set(self.x), congruences=congruences))
            if len(expr) > 32000:
                raise SearchStopped("large certificate")
            parts.append(f"(pc != {i} or ({expr}))" if self.tagged else f"({expr})")
        text = " and ".join(parts) or "True"
        loop = self.loop
        parser = InvariantParser(loop.names)
        formula = parser.boolean(parser.parse(text, "invariant"), loop.state)
        later = rename(formula, loop.state, loop.next_state)
        for counterexample in (z3.And(loop.precondition, z3.Not(formula)),
                               z3.And(formula, loop.guard, loop.transition, z3.Not(later)),
                               z3.And(formula, loop.exit_condition, z3.Not(loop.postcondition))):
            if sat_model(counterexample, budget) is not None:
                raise SearchStopped("location candidate rejected")
        budget.remaining_ms()
        return text


def violation(graph, inv, budget, *, goals=True, teacher=None, only_goals=False):
    """Witness a positive, negative or implication for the reduced graph."""
    if teacher is not None:
        if graph is not teacher.graph:
            raise ValueError("counterexample cache belongs to a different graph")
        budget.remaining_ms()
    for (i, j), edge in graph.edges.items():
        if (j is None and not goals) or (j is not None and only_goals):
            continue
        if (i is not None and z3.is_false(inv[i])) or (j is not None and z3.is_true(inv[j])):
            continue
        if teacher is None:
            before = inv[i] if i is not None else z3.BoolVal(True)
            later = rename(inv[j], graph.x, graph.y) if j is not None else z3.BoolVal(False)
            model = sat_model(z3.And(before, edge, z3.Not(later)), budget)
        else:
            model = teacher.check((i,j),edge,inv,budget)
        if model is not None:
            source = None if i is None else (i, state_values(model, graph.x))
            target = None if j is None else (j, state_values(model, graph.y))
            return source, target
    return None


def affine_columns(graph, budget):
    """Generate optional per-location equalities from growing spans of sample points."""
    from .algebra import nullspace
    from .ice import dot

    points = {i: [] for i in graph.live}
    columns = {i: [] for i in graph.live}
    inv = {i: z3.BoolVal(False) for i in graph.live}
    # Every non-covered witness strictly increases the affine dimension at
    # one node. Wide graphs use the fixed template bank without this pass.
    if sum(n+1 for n in graph.live.values()) > 64:
        return columns
    for _ in range(sum(n+1 for n in graph.live.values())):
        found = violation(graph, inv, budget, goals=False)
        if found is None:
            break
        _, (i, point) = found
        width = graph.live[i]
        points[i].append(point[:width])
        origin = points[i][0]
        vectors = [tuple(x-y for x, y in zip(p, origin)) for p in points[i][1:]]
        columns[i] = [Predicate(a, dot(a, origin), equality=True) for a in nullspace(vectors, width)]
        inv[i] = z3.And(*(a.encode(graph.x[:width]) for a in columns[i])) if columns[i] else z3.BoolVal(True)
    # A point produced by a step from an overapproximation is not necessarily
    # reachable. Only the proposed columns, never these points, enter ICE.
    return columns


class LocationMasks:
    """Disjoint per-location predicate blocks, linked by global implication samples."""

    def __init__(self, graph, budget):
        self.graph = graph
        self.blocks = {}
        self.cache = {}
        self.pos, self.neg, self.edges = [], [], []
        self.selector = None
        self.teacher = None
        columns = affine_columns(graph, budget)
        offset = 0
        for i, width in graph.live.items():
            frame = replace(graph.loop, state=graph.x[:width], bool_slots=())
            bank = GuardedSearch(frame, (), budget)
            # A false column can exclude the entire location until a fact or
            # implication requires a state at that location.
            extra = [Predicate((0,)*width, -1), *columns[i]]
            size = len(extra) + bank.levels[-1]
            self.blocks[i] = offset, size, extra, bank
            offset += size
            if offset > 524288:
                raise SearchStopped("location mask limit")
        self.size = offset

    def rejection(self, sample):
        if sample not in self.cache:
            i, point = sample
            offset, _, extra, bank = self.blocks[i]
            local = sum(1 << k for k, p in enumerate(extra) if not p.holds(point))
            local |= bank.reject(point) << len(extra)
            self.cache[sample] = local << offset
        return self.cache[sample]

    def refine(self, source, target):
        if source is None and target is None:
            # A feasible fact-to-goal path is not by itself a replayed trace.
            raise SearchStopped("unblocked goal")
        if source is None:
            self.pos.append(self.rejection(target))
        elif target is None:
            self.neg.append(self.rejection(source))
        else:
            self.edges.append((self.rejection(source), self.rejection(target)))

    def select(self, budget):
        if self.selector is not None:
            selected = self.selector.select(self.pos, self.neg, self.edges, budget)
        else:
            live = viable_mask((1 << self.size)-1, self.pos, self.neg, self.edges, budget)
            if live is None:
                return None
            selected = repair(live, self.neg, self.edges, budget)
        if selected is None:
            return None
        inv = {}
        for i, (offset, size, extra, bank) in self.blocks.items():
            local = (selected >> offset) & ((1 << size)-1)
            clauses = []
            while local:
                bit = local & -local
                k = bit.bit_length()-1
                item = extra[k] if k < len(extra) else bank.decode(k-len(extra))
                clauses.append(item.encode(self.graph.x[:bank.width]))
                local ^= bit
            inv[i] = z3.simplify(z3.And(*clauses)) if clauses else z3.BoolVal(True)
        return inv

    def learn(self, budget, stats, *, elastic=False, local_or=False, progress=None):
        expanded = False
        start = monotonic()
        limit = MAX_ROUNDS + (MAX_ROUNDS//2 if elastic else 0)
        extra = getattr(progress, "extra_limit", 0)
        self.forced = set() if extra else None
        for i in range(limit if progress is None else 2*limit+extra):
            if i >= MAX_ROUNDS:
                # Reuse spare time only if this tier is still refining.
                # Estimate one round and leave a margin for the certificate.
                now = monotonic()
                if budget.deadline - now <= .100 + (now-start)/i:
                    break
                stats["extra_mask_rounds"] = i + 1 - MAX_ROUNDS
            stats["mask_rounds"] += 1
            inv = None if expanded else self.select(budget)
            if inv is None and local_or:
                # Reuse every inter-location implication and the original deadline.
                from .local_or import select_local
                expanded = True
                inv = select_local(self, budget, stats)
            if inv is None:
                break
            sample = violation(self.graph, inv, budget, teacher=self.teacher)
            if sample is None:
                return inv
            if extra:
                progress.candidate(tuple(e.hash() for e in inv.values()))
            self.refine(*sample)
            stats["mask_samples"] += 1
            if progress is not None and not progress.record(sample, i+1, limit):
                break
        return None


def hull_window(graph, stats, remaining_ms):
    """Budget a single early fit, leaving time for masks and trace completion."""
    if (not 3 <= len(graph.x) <= 5 or not 1 <= len(graph.live) <= 5 or
            stats.get("translation_stop") not in ("nonuniform intermediate step", "no constant tail")):
        return 0
    cap = min(1500, (remaining_ms-1000)//3)
    return cap if cap >= 500 else 0


def attempt(loop, masks, wall, *, stable=False, local_or=False, adaptive=False, protected=False,
            relation_model=False, early=None, shared=None, extend=False, incremental=False,
            incremental_local=False, incremental_queries=False, summaries=False, balanced=False,
            translations=False, finite_moves=False, quadratic=False, progress_budget=False, sampling=False,
            goal_guided=False):
    """Use a bounded part of the remaining completion time after ordinary ICE."""
    tagged = len(loop.relation_arities) > 1
    if (not loop.relation_edges or loop.bool_slots or not (tagged or masks)
            or not any(loop.relation_arities)):
        return None, {}
    left = int((wall.deadline-monotonic())*1000)
    if left < 200:
        return None, {}
    start = monotonic()
    deadline = start + min(4.0, left/1500)
    if balanced and tagged:
        deadline = start + min(6.0, .79*left/1000)
    stats = dict(backward_rounds=0, mask_rounds=0, mask_samples=0, cutpoints=0, stop="", queries=0)
    if tagged and early:
        from .headroom import proof_end
        end = proof_end(start, wall.deadline, deadline, early)
        stats["prefix_grant_ms"] = round(1000*(end-deadline), 3)
        deadline = end
    if translations and tagged and masks and relation_model:
        from .translation_closure import attempt as close
        result = close(loop,wall,stats,finite_moves=finite_moves)
        if result is not None:
            stats.update(stop="proved",elapsed_ms=round((monotonic()-start)*1000,3))
            return result,stats
    result = None
    graph = Graph(loop)
    compressed = False
    stages = [BACKWARD, MASKS]
    if summaries and tagged and masks:
        from . import component_summary
        stages.insert(1, component_summary.REASON)
    scheduled = False
    for stage in stages:
        if (sampling == "early-hull" and compressed and not scheduled and
                quadratic and tagged and relation_model):
            cap = hull_window(graph, stats, int((min(deadline,wall.deadline)-monotonic())*1000))
            if cap:
                from .sample_hull import attempt as fit
                scheduled = True
                stats["sample_early_ms"] = cap
                result = fit(graph,wall,stats,profile="lean-hull",limit_ms=cap)
                if result:
                    stats["stop"] = "proved"
                    break
        if (stage == BACKWARD and not tagged) or (stage == MASKS and not masks):
            continue
        # D has the same time slice in both profiles. Keep a reserve for
        # certificate checking and trace completion under the original wall.
        end = min(deadline, start+1.5) if stage == BACKWARD else deadline
        if stage not in (BACKWARD,MASKS):
            end = min(deadline-.4, monotonic()+.85)
        if monotonic() >= end:
            continue
        budget = Budget(1)
        budget.deadline = end
        progress = None
        try:
            if stage == BACKWARD:
                graph.compress(budget)
                compressed = True
                stats["cutpoints"] = len(graph.live)
                if goal_guided and len(graph.live)<=4:
                    from .steady import goal_zones
                    inv = goal_zones(graph, budget, stats)
                    if inv is not None:
                        stats["goal_fixed_point"] = True
                    else:
                        inv = graph.backward(budget, stats)
                else:
                    inv = graph.backward(budget, stats)
            elif stage != MASKS:
                inv = component_summary.learn(graph,budget,stats)
            else:
                stats["cutpoints"] = len(graph.live)
                learner = LocationMasks(graph, budget)
                stats["mask_columns"] = learner.size
                if incremental:
                    from .incremental_masks import IncrementalSelector
                    learner.selector = IncrementalSelector(learner.size)
                learner.incremental_local = incremental_local
                if incremental_queries:
                    from .edge_queries import EdgeQueries
                    learner.teacher = EdgeQueries(graph, stats)
                if extend and protected:
                    from .elastic import ElasticRefinement
                    progress = ElasticRefinement.location(budget, wall, stats, tagged, len(graph.removed))
                    if progress_budget and tagged:
                        progress.allow_progress(wall)
                elif protected:
                    from .reserve import ReservedRefinement
                    progress = ReservedRefinement.location(budget, wall, stats, tagged, shared)
                elif adaptive and tagged:
                    from .progress import Refinement
                    progress = Refinement(budget, wall.deadline-1.25, stats)
                inv = learner.learn(budget, stats, elastic=stable, local_or=local_or and tagged,
                                    progress=progress)
                if incremental:
                    stats.update(edge_visits=learner.selector.edge_visits,
                                 reused_filters=learner.selector.reused,
                                 scanned_filters=learner.selector.filters)
            if inv is not None:
                if stable and stage == BACKWARD:
                    # A concrete candidate can borrow unused mask time for
                    # restoration and checking. Never extend the shared slice.
                    stats["candidate_ms"] = round((monotonic()-start)*1000, 3)
                    budget.deadline = deadline
                if protected and stage == MASKS:
                    progress.checking()
                reason = LOCAL_OR if stats.get("local_rounds") else stage
                if relation_model and tagged:
                    text = graph.certificate(inv, budget, relation_model=True)
                else:
                    text = graph.certificate(inv, budget, congruences=stable)
                if stage == BACKWARD and stats.get("goal_fixed_point"):
                    reason = "goal zones verified all three conditions"
                result = reason, text
                stats["stop"] = "proved"
                break
            stats["stop"] = "no hypothesis"
        except (SearchStopped, ValueError, z3.Z3Exception, RecursionError) as exc:
            stats["stop"] = str(exc)[:100]
            if stable and stage == BACKWARD:
                stats["backward_stop"] = stats["stop"]
            # Compression may have been interrupted halfway through a vertex.
            # Retain a completed reduction even if a backward step timed out.
            if stage == BACKWARD and masks and not compressed:
                graph = Graph(loop)
        finally:
            if protected and progress is not None:
                progress.finish()
            stats["queries"] += sum(budget.queries.values())
    if (quadratic and not result and tagged and relation_model and compressed
            and stats.get("translation_stop") in ("nonuniform intermediate step","no constant tail")
            and wall.deadline-monotonic()>1.0):
        # A nonconstant update may induce a polynomial recurrence. Keep all
        # prior search order and the certificate/error-completion reserve.
        if sampling and not scheduled and 3<=len(graph.x)<=5:
            from .sample_hull import attempt as fit
            result = fit(graph,wall,stats,profile="lean-hull" if sampling=="early-hull" else sampling)
        if not result:
            from .quadratic_summary import attempt as infer
            result = infer(graph,wall,stats)
        if result:
            stats["stop"] = "proved"
    stats["elapsed_ms"] = round((monotonic()-start)*1000, 3)
    return result, stats
