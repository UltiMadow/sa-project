"""Chronological provenance, symbolic path feasibility and local diagnostics."""

from copy import deepcopy
import json
from unittest import TestCase
from unittest.mock import patch

from evaluation import chc_paths
from evaluation.chc_path_probes import counterfactual
from loopinv import contexts, verify
from loopinv.chc import parse_chc
from loopinv.context_path import check_path
from loopinv.ice import Budget, Counterexample, SearchStopped
from loopinv.provenance import History, Recorder

# Both ends of the interval are real facts. The midpoint enables a real edge,
# but no execution connects those facts to its source.
SAFE = """
(declare-fun R (Bool Bool Int) Bool)
(assert (R false false 0))
(assert (R false false 2))
(assert (=> (R false false 1) (R true false 7)))
(assert (=> (R true false 7) (R true true 9)))
(assert (=> (R true true 9) false))
"""
P, Q, X, Y, BAD = (0,0,0), (0,0,2), (0,0,1), (1,0,7), (1,1,9)
EXAMPLES = (
    Counterexample("preservation",Y,BAD),
    Counterexample("initialization",P),
    Counterexample("preservation",(0,1,1),BAD),  # disabled
    Counterexample("initialization",Q),
    Counterexample("initialization",P),  # redundant
    Counterexample("preservation",X,Y),
    Counterexample("exit",BAD),
)


def collect(program, history=EXAMPLES):
    recorder, stats = Recorder(), {}
    contexts.refine(program.loop, history, Budget(3000), stats, provenance=recorder)
    return json.loads(json.dumps(recorder.log))


class ProvenanceTests(TestCase):
    def setUp(self):
        self.program = parse_chc(SAFE)
        self.log = collect(self.program)

    def test_unordered_seed_disabled_and_redundant(self):
        history = History(self.program.loop, self.log)
        self.assertEqual([e.index for e in history.events],[1,3,4,5,0])
        self.assertEqual(history.events[2].operation,"redundant")
        self.assertEqual([l.version.number for l in history.path()],[2,4,5])
        self.assertEqual(history.path()[0].demand,X)
        self.assertEqual(history.origin,"seed-exit")
        self.assertEqual(history.index,6)
        self.assertEqual(history.supports(history.path()[0]), {P,Q})

    def test_earliest_cover_excludes_future_members(self):
        other = SAFE+"(assert (R false false 3))"
        p = parse_chc(other)
        h = History(p.loop, collect(p,EXAMPLES+(Counterexample("initialization",(0,0,3)),)))
        first = h.path()[0]
        self.assertEqual(first.version.operation,"join")
        self.assertEqual(h.supports(first), {P,Q})
        self.assertEqual(h.supports(first, at_use=True), {P,Q,(0,0,3)})
        with self.assertRaises(ValueError):
            h.cover(X,2)

    def test_same_point_real_edges_spurious_composition(self):
        result = check_path(self.program,self.log)
        self.assertEqual(result, dict(result="spurious", blocked="step", blocked_at=1,
                                      loss=0, cube=[[2,1]]))
        probe = counterfactual(History(self.program.loop,self.log), 0)
        self.assertEqual(probe["reachable"],[])
        self.assertTrue(probe["hull"])
        self.assertFalse(probe["single"])
        self.assertIn(" or ", probe["pair"])
        self.assertEqual(probe["frontier"]["depth"],0)

    def test_true_trace_replayed_on_original_chcs(self):
        # A different edge realizes the same sequence. Fixing each frame to
        # its recorded source would incorrectly dismiss this feasible trace.
        p = parse_chc(SAFE+"(assert (=> (R false false 0) (R true false 7)))")
        result = check_path(p,collect(p))
        self.assertEqual(result["result"],"feasible")
        self.assertEqual(result["loss"],0)
        self.assertEqual(result["trace"]["states"],list(map(list,[P,Y,BAD])))
        p.check_trace(result["trace"])
        with patch.object(type(p), "check_trace", side_effect=ValueError("replay failed")):
            with self.assertRaisesRegex(ValueError,"replay failed"):
                check_path(p,collect(p))

    def test_zero_depth_and_exit_only_failure(self):
        prefix = SAFE.split("(assert (=>")[0]
        for n, result in [(0,"feasible"),(1,"spurious")]:
            p = parse_chc(prefix+f"(assert (=> (R false false {n}) false))")
            log = collect(p,[EXAMPLES[1], EXAMPLES[3], Counterexample("exit",(0,0,n))])
            answer = check_path(p,log)
            self.assertEqual(answer["result"],result)
            if n:
                self.assertEqual(answer["blocked"],"exit")
            else:
                self.assertEqual(answer["trace"]["depth"],0)

    def test_live_init_and_transition_query(self):
        # Check for bad states at iteration 8 after at least one step.
        p = parse_chc("""
            (declare-fun R (Bool Bool Int) Bool)
            (assert (R false false 0))
            (assert (forall ((x Int)) (=> (and (R false false x) (< x 20))
                      (R false false (+ x 1)))))
            (assert (=> (R false false 1) false))""")
        # Force enough distinct cut values to reach the periodic check.
        from dataclasses import replace
        p = replace(p,loop=replace(p.loop,constants=tuple(range(8))))
        log = collect(p,())
        self.assertEqual(log["events"][0][0],"init")
        self.assertEqual(log["events"][1][:3],["step",2,[0,0,0]])
        self.assertEqual(log["collision"],["exit",9,[0,0,1]])
        self.assertEqual(check_path(p,log)["result"],"feasible")

    def test_incorrect_provenance_is_rejected(self):
        for change in (lambda l:l.update(program="unrelated"),
                       lambda l:l["events"][3].__setitem__(2,[0,0,4]),
                       lambda l:l["events"][2].__setitem__(4,True),
                       lambda l:l["events"][3].__setitem__(2,[0,0,0]),
                       lambda l:l["events"][0].__setitem__(3,[0,0,True]),
                       lambda l:l.update(collision=None),
                       lambda l:l.update(bits=[0,0])):
            broken = deepcopy(self.log)
            change(broken)
            with self.assertRaises(ValueError):
                check_path(self.program,broken)

    def test_timeout_never_becomes_negative_evidence(self):
        self.assertEqual(check_path(self.program,self.log,Budget(0))["result"],"unknown")
        with patch.object(Budget,"check",side_effect=SearchStopped("unknown")):
            self.assertEqual(check_path(self.program,self.log)["result"],"unknown")

    def test_optional_recorder_and_original_proof(self):
        p = parse_chc(SAFE.replace("false false 1","false true 1"))
        rec = Recorder()
        result = contexts.refine(p.loop, (), Budget(3000), {}, provenance=rec)
        self.assertIsNone(rec.log["collision"])
        p.check_invariant(result[1])
        output,_ = verify.run_guided(p.loop,verify.INCREMENTAL_QUERIES,provenance=Recorder())
        self.assertEqual(output["status"],"PROVED")
        p.check_invariant(output["invariant"])

    def test_fixed_cohort(self):
        selected,hits = chc_paths.targets()
        self.assertEqual(set(hits),set(chc_paths.plans()))
        self.assertEqual(len(selected),43)
        self.assertEqual(sum(hit["bad"] in hit["points"] for hit in hits.values()),24)

    def test_shorter_deadlocked_execution_counts(self):
        from evaluation.chc_path_probes import unrestricted
        from loopinv.bmc import Unrolling
        # P is an initial state without any successor.
        self.assertEqual(unrestricted(Unrolling(self.program.loop),P,2,Budget(3000)), [0])

    def test_sample_separator_can_exclude_real_states(self):
        from evaluation.chc_path_probes import challenge
        p = parse_chc(SAFE+"(assert (R false false 1))")
        history = History(p.loop,collect(p))
        probe = challenge(history,history.path()[0],0)
        self.assertEqual(probe["result"],"rejected")
        self.assertEqual(probe["depth"],0)
        self.assertEqual(tuple(probe["states"][0]),X)
        self.assertEqual(check_path(p,collect(p))["result"],"feasible")

    def test_single_point_rounding_and_missing_cut(self):
        from evaluation.chc_path_probes import geometry, challenge
        from dataclasses import replace
        p = parse_chc("""
            (declare-fun R (Bool Bool Int) Bool)
            (assert (R false false 7))
            (assert (=> (R false false 9) false))""")
        p = replace(p,loop=replace(p.loop,constants=(0,1)))
        log = collect(p,[Counterexample("initialization",(0,0,7)), Counterexample("exit",(0,0,9))])
        history = History(p.loop,log)
        link = history.path()[0]
        self.assertTrue(geometry(history,link,Budget(3000))["single"])
        self.assertEqual(challenge(history,link,0)["result"],"absent")
        self.assertEqual(check_path(p,log)["blocked"],"exit")

    def test_published_tables_and_wrong_links(self):
        from evaluation import chc_path_report as report
        rows = report.build(chc_paths.ARCHIVE)
        self.assertEqual(len(rows),86)
        natural = [r for r in rows if r["mode"]=="natural" and r["original"]=="same-point"]
        self.assertEqual(len(natural),24)
        self.assertTrue(all(r["result"]=="spurious" and r["bad_match"] for r in natural))
        self.assertTrue(all(r["loss"]<=r["frontier"]<r["depth"] for r in natural))
        selected,hits = chc_paths.targets()
        h = natural[0]["sha256"]
        log = chc_paths.read(chc_paths.ARCHIVE/"natural.jsonl")[h]
        check = chc_paths.read(chc_paths.ARCHIVE/"natural-checks.jsonl")[h]
        check["path"][0]["used_at"] = 1
        with self.assertRaisesRegex(ValueError,"non-causal"):
            report.record("natural", selected[h], hits[h], log, check)
