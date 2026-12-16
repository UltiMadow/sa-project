import json
import unittest
from itertools import product

import z3

from evaluation.guidance_report import validate_join, validate_prediction
from evaluation.relation_audit import check_counts, check_update
from loopinv.depth import RELATION_MODES
from loopinv.graph import CounterexampleGraph
from loopinv.guided import _paired_goals, guided_bmc
from loopinv.history import Snapshot
from loopinv.ice import Counterexample
from loopinv.model import parse_loop
from loopinv.relations import Projection, pair_coordinates, projections
from loopinv.trace import check_trace


def start(*p):
    return Counterexample("initialization", p)


def edge(p, q):
    return Counterexample("preservation", p, q)


def end(*p):
    return Counterexample("exit", p)


def reset():
    return parse_loop(dict(variables=["x", "y"], pre="x == 0 and y == 0", guard="x < 8",
                           branches=[dict(updates={"x": "x+1", "y": "0"}),
                                     dict(updates={"x": "x+1", "y": "y+1"})],
                           post="y < 8"))


BAD_LEAF = (start(0, 0), edge((0, 0), (1, 1)), edge((1, 1), (2, 0)),
            edge((7, 7), (8, 8)), end(8, 8))


class ProjectionTests(unittest.TestCase):
    def test_last_reset_and_extreme_steps(self):
        p = Projection((1,), (1,), (0,))
        self.assertEqual(p.check((1,), (999,), 996), ("range", None))
        self.assertEqual(p.check((2,), (999,), 997), (None, 1))
        self.assertEqual(p.check((5,), (2,), 3), (None, None))
        self.assertEqual(p.check((0,), (0,), 1), (None, None))
        self.assertEqual(Projection((1,), (), (2,)).check((3,), (3,), 1), ("reset", None))
        self.assertEqual(p.check((0,), (1,), 0), ("identity", None))

    def test_residue_is_relative_to_number_of_steps(self):
        p = Projection((1,), (-1, 3), ())
        self.assertEqual(p.check((0,), (1,), 2), ("residue", None))
        self.assertEqual(p.check((0,), (2,), 2), (None, None))
        self.assertEqual(p.check((0,), (-2,), 2), (None, -1))

    def test_exhaustive_small_signed_updates_never_exclude_a_path(self):
        for ds, resets in product([(), (-2,), (0,), (2,), (-2, 0, 2), (-3, 1)],
                                  [(), (0,), (-2, 3)]):
            if not ds and not resets:
                continue
            p = Projection((1,), ds, resets)
            for s in range(-2, 3):
                paths = {(s,)}
                for k in range(5):
                    for path in paths:
                        reason, slope = p.check((s,), (path[-1],), k)
                        self.assertIsNone(reason, (p, path))
                        if slope is not None:
                            self.assertTrue(all(b-a == slope for a, b in zip(path, path[1:])))
                    paths = {path+(t,) for path in paths
                             for t in (*resets, *(path[-1]+d for d in ds))}

    def test_differences_and_general_linear_relations(self):
        loop = parse_loop(dict(variables=["x", "y", "z"], pre="True", guard="True", post="False",
                               branches=[dict(updates={"x": "x+1", "z": "z+2"}),
                                         dict(updates={"y": "y+1", "z": "z+3"})]))
        normals = {p.normal: p for p in projections(loop)}
        self.assertIn((1, -1, 0), normals)
        self.assertEqual(normals[(2, 3, -1)].increments, (0,))
        self.assertEqual(normals[(2, 3, -1)].check((0, 0, 0), (1, 1, 4), 2)[0], "range")

    def test_unsupported_branch_drops_projection(self):
        loop = parse_loop(dict(variables=["x", "y"], pre="True", guard="True", post="False",
                               branches=[dict(updates={"x": "x+1", "y": "y+1"}),
                                         dict(updates={"x": "x+1", "y": "x+y"})]))
        self.assertNotIn((0, 1), [p.normal for p in projections(loop)])
        with self.assertRaisesRegex(ValueError, "projected step"):
            check_update(loop, Projection((0, 1), (1,), ()))

    def test_independent_count_encoding_detects_wrong_decisions(self):
        p = Projection((1,), (1,), (0,))
        pair = dict(start=(1,), end=(2,), gap=3)
        with self.assertRaises(ValueError):
            check_counts(p, pair)
        with self.assertRaises(ValueError):
            check_counts(p, pair, forced=1)
        check_counts(p, dict(pair, end=(5,)))
        check_counts(p, dict(pair, end=(4,)), forced=1)


class RelationSearchTests(unittest.TestCase):
    def test_recover_an_ancestor_only_when_all_frontier_pairs_fail(self):
        loop = reset()
        snap = Snapshot.capture(loop, BAD_LEAF)
        snap.validate(loop)
        pruned = guided_bmc(loop, snap, "relation-prune", fallback=False, max_depth=8)
        self.assertEqual((pruned["status"], pruned["queries"]), ("UNKNOWN", 0))
        full = guided_bmc(loop, snap, "relation", fallback=False, max_depth=8)
        self.assertEqual((full["prefix"], full["gap"], full["suffix"], full["queries"]), (1, 6, 1, 1))
        self.assertEqual(full["relations"]["pairs"][0]["retreat"], 1)
        self.assertEqual(full["relations"]["pairs"][0]["slopes"], [(1, 1)])
        check_trace(loop, full["trace"])
        limited = guided_bmc(loop, snap, "relation", fallback=False, max_depth=7)
        self.assertEqual((limited["status"], limited["queries"]), ("UNKNOWN", 0))
        retry = guided_bmc(loop, snap, "relation-prune", max_depth=8)
        self.assertEqual((retry["via"], retry["plain_queries"]), ("fallback", 9))

    def test_keep_compatible_leaf_and_prune_shorter_impossible_gap(self):
        loop = reset()
        history = BAD_LEAF + (edge((2, 0), (3, 1)), edge((1, 1), (2, 2)))
        Snapshot.capture(loop, history).validate(loop)
        for mode in RELATION_MODES:
            r = guided_bmc(loop, history, mode, fallback=False)
            self.assertEqual((r["predicted_gaps"], r["queries"], r["depth"]), ([5], 1, 8))
            self.assertEqual(r["relations"]["rejected"][0]["gap"], 4)
            self.assertEqual(r["relations"]["pairs"][0]["retreat"], 0)
            check_trace(loop, r["trace"])

    def test_pair_selector_excludes_cartesian_cross_product(self):
        loop = reset()
        pairs = [dict(start=(0, 0), end=(3, 3)), dict(start=(0, 1), end=(3, 4))]
        before, after = _paired_goals(loop, pairs)
        after = z3.substitute(after, *zip(loop.state, loop.next_state))
        solver = z3.Solver()
        solver.add(before, after, loop.state[1] == 0, loop.next_state[1] == 4)
        self.assertEqual(solver.check(), z3.unsat)

    def test_tighten_only_on_unanimous_start_and_slope(self):
        p = dict(start=(0, 0), slopes=[(1, 1)])
        for other in [dict(p, slopes=[]), dict(p, start=(0, 1)), dict(p, slopes=[(1, -1)])]:
            self.assertNotIn(1, pair_coordinates(reset(), [p, other], tighten=True))
        self.assertNotIn(1, pair_coordinates(reset(), [p], tighten=False))
        self.assertEqual(pair_coordinates(reset(), [p], tighten=True)[1], (0, 1))

    def test_validate_archived_ancestor_and_reject_forged_plan(self):
        loop = reset()
        graph = CounterexampleGraph(BAD_LEAF)
        result = guided_bmc(loop, BAD_LEAF, "relation", fallback=False)
        row = {k: json.dumps(v) if k in ("progress", "predicted_gaps", "trace", "relations") else v
               for k, v in result.items()}
        validate_prediction(loop, graph, row, "relation")
        validate_join(loop, graph, "relation", row)
        forged = dict(row, relations=json.dumps(dict(pairs=[], rejected=[])))
        with self.assertRaisesRegex(ValueError, "schedule"):
            validate_prediction(loop, graph, forged, "relation")
        with self.assertRaisesRegex(ValueError, "endpoint pairs"):
            validate_join(loop, graph, "relation", forged)
