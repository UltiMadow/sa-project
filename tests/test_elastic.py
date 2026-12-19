"""Safety boundaries and differential checks for the elastic late learners."""

from itertools import product
from random import Random
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

from loopinv import contexts, locations, verify
from loopinv.chc import parse_chc
from loopinv.elastic import ElasticRefinement, EXTRA, BLOCK
from loopinv.ice import Budget, SearchStopped
from loopinv.local_or import LocalSeparators, OrderedSeparators
from loopinv.reserve import ReservedRefinement


def clock(end):
    return SimpleNamespace(deadline=end)


class ElasticBudgetTests(TestCase):
    def setUp(self):
        self.now = self.enterContext(patch("loopinv.elastic.monotonic",return_value=0.))
        self.enterContext(patch("loopinv.reserve.monotonic",return_value=0.))
        self.stats = {}
        self.plan = ElasticRefinement.location(clock(6.),clock(10.),self.stats,True,20)

    def step(self, n, unique=True, fresh=True):
        self.now.return_value = n*.01
        self.plan.candidate(n if unique else 0)
        return self.plan.record(n if fresh else 0,n,192)

    def test_grants_one_block_only_at_a_boundary(self):
        for n in range(1,384):
            self.assertTrue(self.step(n))
        self.assertNotIn("block_rounds",self.stats)
        self.assertTrue(self.step(384))
        self.assertEqual(self.stats["block_rounds"],BLOCK)
        for n in range(385,512):
            self.assertTrue(self.step(n))
        self.assertEqual(self.stats["block_rounds"],EXTRA)
        self.assertFalse(self.step(512))
        self.assertEqual(self.stats["refinement_stop"],"round cap")

    def test_repeating_candidates_cannot_renew(self):
        for n in range(1,384):
            self.assertTrue(self.step(n,unique=False))
        self.assertFalse(self.step(384,unique=False))
        self.assertEqual(self.stats["refinement_stop"],"repeated candidates")

    def test_repeating_witnesses_stop_before_renewal(self):
        for n in range(1,192):
            self.assertTrue(self.step(n,fresh=False))
        self.assertFalse(self.step(192,fresh=False))
        self.assertEqual(self.stats["refinement_stop"],"repeated witnesses")

    def test_expiration_is_final_for_both_search_and_check(self):
        self.plan.budget.deadline = .01
        self.assertFalse(self.step(1))
        self.plan.checking()
        self.assertEqual(self.plan.budget.deadline,.01)

    def test_dynamic_certificate_allowance_preserves_trace_time(self):
        self.stats["local_pairs"] = 1
        child = clock(4.)
        self.now.return_value = 3.9
        plan = ElasticRefinement.location(child,clock(8.),self.stats,True,20)
        plan.checking()
        self.assertAlmostEqual(child.deadline,5.15)
        self.assertAlmostEqual(self.stats["check_left_ms"],1250)
        short = ElasticRefinement.location(clock(4.),clock(5.7),{},True,25)
        short.checking()
        self.assertAlmostEqual(short.budget.deadline,4.2)

    def test_single_graph_and_context_keep_their_following_phases(self):
        self.now.return_value = .98
        graph = ElasticRefinement.location(clock(1.),clock(10.),{},False,0)
        graph.checking()
        self.assertEqual(graph.budget.deadline,1.)
        parent = clock(2.3)
        regions = ElasticRefinement.context(clock(1.),parent,{})
        regions.checking()
        self.assertAlmostEqual(regions.budget.deadline,parent.deadline-1.)

    def test_fixed_A_still_stops_at_384(self):
        plan = ReservedRefinement.location(clock(6.),clock(10.),{},True)
        for n in range(1,384):
            self.assertTrue(plan.record(n,n,192))
        self.assertFalse(plan.record(384,384,192))

    def test_live_location_learner_can_finish_on_395_without_restart(self):
        budget = Budget(5000)
        stats = dict(mask_rounds=0,mask_samples=0)
        plan = ElasticRefinement.location(budget,Budget(8000),stats,True,8)
        count = []
        expr = SimpleNamespace(hash=lambda:len(count))
        learner = SimpleNamespace(graph=None, teacher=None, select=lambda _: {1:expr},
                                  refine=lambda a,b:count.append((a,b)))
        with patch.object(locations,"violation",side_effect=[(n,n+1) for n in range(394)]+[None]):
            result = locations.LocationMasks.learn(learner,budget,stats,elastic=True,progress=plan)
        self.assertEqual(result,{1:expr})
        self.assertEqual(stats["mask_rounds"],395)
        self.assertEqual(len(count),394)
        self.assertEqual(stats["block_rounds"],32)


def masks():
    # Two disjoint locations. Each has an extra column and three axes,
    # each axis with four sorted thresholds.
    bank = SimpleNamespace(constants=(-2,0,1,3))
    return SimpleNamespace(size=26, blocks={i:(i*13,13,[None],bank) for i in (0,1)},
                           pos=[],neg=[],edges=[],forced=set())


def point(location, counts):
    bits = 1
    for i,k in enumerate(counts):
        bits |= ((1 << k)-1) << (1+4*i)
    return bits << (13*location)


class OrderedSeparatorTests(TestCase):
    def test_every_first_choice_matches_full_scan(self):
        bank = masks()
        points = [point(i,counts) for i in (0,1) for counts in product(range(5),repeat=3)]
        random = Random(17)
        # As required states accumulate, all cached impossible separations must remain impossible.
        for p in random.sample(points,24):
            bank.pos.append(p)
            ordered = OrderedSeparators(bank,Budget(5000))
            baseline = LocalSeparators(bank,Budget(5000))
            for q in points:
                self.assertEqual(ordered.options(q),baseline.options(q))
        self.assertTrue(bank.forced)

    def test_implication_closure_keeps_cross_location_choice_order(self):
        rng = Random(11)
        points = [point(i,v) for i in (0,1) for v in product(range(5),repeat=3)]
        for _ in range(40):
            bank = masks()
            bank.pos.extend(rng.sample(points,4))
            bank.neg.extend(rng.sample(points,2))
            for _ in range(8):
                bank.edges.append(tuple(rng.sample(points,2)))
                fast = OrderedSeparators(bank,Budget(3000)).select()
                ref = LocalSeparators(bank,Budget(3000)).select()
                self.assertEqual(fast,ref)

    def test_one_axis_lookup_skips_impossible_thresholds(self):
        bank = masks()
        bank.pos = [point(0,(4,4,4))]
        q = point(0,(4,4,4))
        fast = OrderedSeparators(bank,Budget(3000))
        ref = LocalSeparators(bank,Budget(3000))
        self.assertEqual(fast.options(q),ref.options(q))
        self.assertLess(fast.visited,ref.visited)


class ElasticIntegrationTests(TestCase):
    def test_multi_relation_candidate_is_checked_on_the_original_rules(self):
        program = parse_chc("""
            (declare-fun A (Int) Bool)
            (declare-fun B (Int) Bool)
            (assert (A 0))
            (assert (forall ((x Int)) (=> (A x) (B (+ x 2)))))
            (assert (forall ((x Int)) (=> (B x) (A (- x 2)))))
            (assert (=> (B 0) false))""")
        proof,_ = locations.attempt(program.loop,True,Budget(3000),protected=True,
                                    stable=True,local_or=True,relation_model=True,extend=True)
        self.assertIsNotNone(proof)
        program.check_invariant(proof[1])

    def test_concrete_violation_is_still_replayed(self):
        program = parse_chc("""
            (declare-fun R (Bool Bool Int) Bool)
            (assert (R false false 0))
            (assert (forall ((x Int)) (=> (R false false x) (R true true (+ x 1)))))
            (assert (=> (R true true 1) false))""")
        answer = verify.solve(program.loop,verify.ELASTIC,timeout_ms=3000)
        self.assertEqual(answer["status"],"VIOLATED")
        program.check_trace(answer["trace"])

    def test_original_rules_reject_unsafe_location_invariant(self):
        program = parse_chc("""
            (declare-fun A (Int) Bool)
            (declare-fun B (Int) Bool)
            (assert (A 0))
            (assert (forall ((x Int)) (=> (A x) (B (+ 2 x)))))
            (assert (=> (B 2) false))""")
        proof, _ = locations.attempt(program.loop,True,Budget(3000),protected=True,
                                     stable=True,local_or=True,relation_model=True,extend=True)
        self.assertIsNone(proof)

    def test_context_timeout_is_not_a_decision(self):
        p = parse_chc("""
            (declare-fun R (Bool Bool Int) Bool)
            (assert (R true true 0))
            (assert (=> (R false false 0) false))""")
        stats = {}
        with patch.object(contexts,"refine",side_effect=SearchStopped("timeout")) as call:
            answer = contexts.attempt(p.loop,(),Budget(3000),stats,protected_wall=Budget(5000),extend=True)
        self.assertIsInstance(call.call_args.args[-1],ElasticRefinement)
        self.assertIsNone(answer)
        self.assertEqual(stats["stop"],"timeout")
