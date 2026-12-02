import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from diffuserdesk.desk import DiffuserDesk
from diffuserdesk.schema import ContractError, FlangeInquiry, RetrofitReview
from diffuserdesk.diffuser_catalog import service as catalog
from diffuserdesk.recall_trial import service
from diffuserdesk.recall_trial.contracts import TrialPolicy
from diffuserdesk.recall_trial.review import determine
from diffuserdesk.recall_trial.service import assign

DATA = json.loads((Path(__file__).resolve().parents[1] / 'sample_data' / 'aeration_replacements.json').read_text(encoding='utf-8'))
POLICY_ROW = DATA['seed']['operations']['recall_trial'][0]
POLICY = TrialPolicy.parse(POLICY_ROW)
ROWS = DATA['seed']['operations']['diffuser_catalog']
CLOCK = DATA['demand']['at']


def demand(actor='operator', at=CLOCK, query=None, **facts):
    base = DATA['demand']
    merged = dict(base['facts']) | facts
    return base | {'actor': actor, 'at': at, 'facts': merged} | ({'query': query} if query else {})


def arm_of(request):
    return assign(POLICY, FlangeInquiry.parse(request))


def probe(actor_names):
    found = {}
    for name in actor_names:
        found.setdefault(arm_of(demand(actor=name)), name)
    return found


class TestPolicyContract(TestCase):
    def test_round_trip(self):
        stored, denied = service.apply_patch([], [POLICY_ROW], 1)
        self.assertEqual(denied, [])
        self.assertEqual(TrialPolicy.parse(stored[0]), POLICY)

    def test_unknown_field_rejected(self):
        stored, denied = service.apply_patch([], [dict(POLICY_ROW, traffic=1)], 1)
        self.assertEqual(stored, [])
        self.assertEqual([row['code'] for row in denied], ['unknown_trial_field'])

    def test_review_window_must_be_inside_trial(self):
        early = dict(POLICY_ROW, review_at=POLICY_ROW['starts'])
        late = dict(POLICY_ROW, review_at=POLICY_ROW['ends'] + 1)
        for row in (early, late):
            _, denied = service.apply_patch([], [row], 1)
            self.assertEqual([entry['code'] for entry in denied], ['invalid_review_window'])

    def test_overlapping_windows_rejected(self):
        other = dict(POLICY_ROW, ref='fusion-v3', starts=POLICY_ROW['review_at'] - 1)
        _, denied = service.apply_patch([], [POLICY_ROW, other], 1)
        self.assertEqual([entry['code'] for entry in denied], ['overlapping_trial_window'])

    def test_reject_duplicate_references(self):
        _, denied = service.apply_patch([], [POLICY_ROW, POLICY_ROW], 1)
        self.assertEqual([row['code'] for row in denied], ['duplicate_patch_key'] * 2)

    def test_unknown_fusion_field_rejected(self):
        row = dict(POLICY_ROW, fusion={'lexical_weight': 1.0, 'boost': 2})
        _, denied = service.apply_patch([], [row], 1)
        self.assertEqual([entry['code'] for entry in denied], ['unknown_fusion_field'])

    def test_tombstone_writes_one_record(self):
        stored, _ = service.apply_patch([], [POLICY_ROW], 1)
        after, denied = service.apply_patch(stored, [{'ref': POLICY_ROW['ref'], 'delete': True}], 2)
        self.assertEqual(denied, [])
        self.assertEqual(after, [])


class TestAssignment(TestCase):
    def setUp(self):
        root = TemporaryDirectory()
        self.addCleanup(root.cleanup)
        self.filename = Path(root.name) / 'trial.sqlite'
        self.engine = DiffuserDesk(self.filename)
        self.engine.publish(DATA['seed'])

    def lookups(self):
        with self.engine.journal.transaction() as db:
            return [dict(row) for row in db.execute('SELECT * FROM lookups ORDER BY id')]

    def test_allocation_recorded_with_shown_refs(self):
        outcome = self.engine.lookup(demand())
        trial = outcome['context']['trial']
        self.assertEqual(trial['experiment'], POLICY_ROW['ref'])
        self.assertEqual(trial['epoch'], str(POLICY_ROW['review_at']))
        rows = self.lookups()
        self.assertEqual(len(rows), 1)
        self.assertEqual((rows[0]['experiment'], rows[0]['arm'], rows[0]['outcome_epoch']),
                         (POLICY_ROW['ref'], trial['arm'], str(POLICY_ROW['review_at'])))
        with self.engine.journal.transaction() as db:
            shown = self.engine.journal.shown_refs(db, outcome['request'])
        self.assertEqual(shown, {item['ref'] for item in outcome['result']})

    def test_same_inquiry_keeps_arm_on_retry_and_restart(self):
        first = self.engine.lookup(demand())
        again = self.engine.lookup(demand())
        self.assertEqual(first['context']['trial'], again['context']['trial'])
        self.assertEqual(first['result'], again['result'])
        reopened = DiffuserDesk(self.filename)
        after_restart = reopened.lookup(demand())
        self.assertEqual(after_restart['context']['trial'], first['context']['trial'])

    def test_distinct_inquiries_cover_both_arms(self):
        found = probe(['operator', 'buyer-a', 'buyer-b', 'buyer-c', 'planner', 'stocker'])
        self.assertEqual(set(found), {'control', 'treatment'})

    def test_no_allocation_outside_collection_window(self):
        for moment in (POLICY_ROW['starts'] - 1, POLICY_ROW['review_at'], POLICY_ROW['ends'] + 5):
            outcome = self.engine.lookup(demand(at=moment))
            self.assertNotIn('trial', outcome['context'])
        rows = self.lookups()
        self.assertTrue(all(row['experiment'] is None for row in rows))

    def test_share_bounds_fix_the_arm(self):
        for share, expected in ((0, 'control'), (1, 'treatment')):
            policy = TrialPolicy.parse(dict(POLICY_ROW, treatment_share=share))
            arms = {assign(policy, FlangeInquiry.parse(demand(actor=name)))
                    for name in ('operator', 'buyer-a', 'buyer-b')}
            self.assertEqual(arms, {expected})

    def test_treatment_arm_uses_variant_fusion(self):
        found = probe(['operator', 'buyer-a', 'buyer-b', 'buyer-c', 'planner', 'stocker'])
        treated = self.engine.lookup(demand(actor=found['treatment']))
        self.assertEqual(treated['context']['recall']['fusion'], POLICY_ROW['fusion'])
        control = self.engine.lookup(demand(actor=found['control']))
        self.assertNotIn('fusion', control['context']['recall'])

    def test_fusion_params_change_fused_scores(self):
        def run(fusion):
            request = demand()
            frame = RetrofitReview(FlangeInquiry.parse(request))
            frame.flange_terms = ('曝气器', '法兰接口', 'aeration')
            frame.fit_trace['rewritten'] = request['query']
            if fusion:
                frame.internal['fusion'] = fusion
            catalog.evaluate(frame, ROWS)
            return {ref: option.score for ref, option in frame.compatible_fittings.items()}
        baseline = run(None)
        variant = run(POLICY_ROW['fusion'])
        self.assertEqual(set(baseline), set(variant))
        self.assertTrue(any(baseline[ref] != variant[ref] for ref in baseline))


class TestFeedback(TestCase):
    def setUp(self):
        root = TemporaryDirectory()
        self.addCleanup(root.cleanup)
        self.engine = DiffuserDesk(Path(root.name) / 'trial.sqlite')
        self.engine.publish(DATA['seed'])
        self.exposure = self.engine.lookup(demand())

    def receipt(self, ref=None, at=20002, receipt='rcpt-1', exposure=None):
        return {'receipt': receipt, 'exposure': exposure or self.exposure['request'],
                'ref': ref or self.exposure['result'][0]['ref'], 'at': at}

    def test_shown_ref_counts(self):
        outcome = self.engine.feedback(self.receipt())
        self.assertTrue(outcome['counted'])
        self.assertIsNone(outcome['reason'])
        self.assertEqual(outcome['arm'], self.exposure['context']['trial']['arm'])
        self.assertEqual(outcome['trial']['state'], 'collecting')

    def test_unshown_ref_does_not_count(self):
        outcome = self.engine.feedback(self.receipt(ref='replacement-d'))
        self.assertFalse(outcome['counted'])
        self.assertEqual(outcome['reason'], 'ref_not_shown')

    def test_replay_returns_same_outcome_and_conflict_on_change(self):
        first = self.engine.feedback(self.receipt())
        replay = self.engine.feedback(self.receipt())
        self.assertTrue(replay['replayed'])
        self.assertEqual(replay | {'replayed': False}, first)
        with self.assertRaises(ContractError) as seen:
            self.engine.feedback(self.receipt(ref='replacement-d'))
        self.assertEqual(seen.exception.code, 'feedback_conflict')

    def test_unknown_exposure_rejected(self):
        with self.assertRaises(ContractError) as seen:
            self.engine.feedback(self.receipt(exposure=9999))
        self.assertEqual(seen.exception.code, 'unknown_exposure')

    def test_unallocated_exposure_rejected(self):
        outside = self.engine.lookup(demand(at=POLICY_ROW['ends'] + 5))
        with self.assertRaises(ContractError) as seen:
            self.engine.feedback(self.receipt(exposure=outside['request']))
        self.assertEqual(seen.exception.code, 'exposure_not_allocated')

    def test_late_receipt_missed_closed_review(self):
        outcome = self.engine.feedback(self.receipt(at=POLICY_ROW['review_at'] + 1))
        self.assertFalse(outcome['counted'])
        self.assertEqual(outcome['reason'], 'review_closed')
        trial = self.engine.status()['trial']
        self.assertEqual(trial['late_receipts'], 1)
        self.assertEqual(trial['decision'], 'defer')
        self.assertEqual(trial['reason'], 'receipts_below_minimum')
        self.assertEqual(trial['arms'][outcome['arm']]['receipts'], 0)


class TestReviewDecision(TestCase):
    def exposures(self, plan):
        rows = []
        for lookup, (arm, segment) in enumerate(plan, 1):
            rows.append((lookup, arm, segment, CLOCK))
        return rows

    def test_collecting_before_review(self):
        outcome = determine(POLICY, [], [], {}, now=POLICY.review_at - 1)
        self.assertEqual(outcome['state'], 'collecting')
        self.assertIsNone(outcome['decision'])

    def test_few_receipts_defers(self):
        exposures = self.exposures([('control', 'a'), ('treatment', 'a')])
        outcome = determine(POLICY, exposures, [], {1: {'x'}, 2: {'x'}}, now=POLICY.review_at)
        self.assertEqual((outcome['decision'], outcome['reason']), ('defer', 'receipts_below_minimum'))

    def test_zero_exposure_arm_never_switches(self):
        relaxed = TrialPolicy.parse(dict(POLICY_ROW, min_receipts=0))
        outcome = determine(relaxed, [], [], {}, now=POLICY.review_at)
        self.assertEqual((outcome['decision'], outcome['reason']), ('defer', 'receipts_below_minimum'))

    def test_switch_when_lift_and_segments_hold(self):
        exposures = self.exposures([('control', 'a'), ('control', 'a'), ('treatment', 'a'), ('treatment', 'a')])
        receipts = [(1, 'x', CLOCK + 1), (3, 'x', CLOCK + 1), (4, 'x', CLOCK + 1)]
        shown = {lookup: {'x'} for lookup in (1, 2, 3, 4)}
        outcome = determine(POLICY, exposures, receipts, shown, now=POLICY.review_at)
        self.assertEqual((outcome['decision'], outcome['reason']), ('switch', 'lift_and_segments_hold'))
        self.assertEqual(outcome['lift'], 0.5)

    def test_lift_below_threshold_defers(self):
        exposures = self.exposures([('control', 'a'), ('control', 'a'), ('treatment', 'a'), ('treatment', 'a')])
        receipts = [(1, 'x', CLOCK + 1), (2, 'x', CLOCK + 1), (3, 'x', CLOCK + 1)]
        shown = {lookup: {'x'} for lookup in (1, 2, 3, 4)}
        outcome = determine(POLICY, exposures, receipts, shown, now=POLICY.review_at)
        self.assertEqual((outcome['decision'], outcome['reason']), ('defer', 'lift_below_threshold'))

    def test_segment_regression_defers_despite_overall_lift(self):
        plan = ([('control', 'old-a')] * 2 + [('treatment', 'old-a')] * 2
                + [('control', 'new-b')] * 2 + [('treatment', 'new-b')] * 4)
        exposures = self.exposures(plan)
        receipts = [(1, 'x', CLOCK + 1), (5, 'x', CLOCK + 1)] + [(lookup, 'x', CLOCK + 1) for lookup in (7, 8, 9, 10)]
        shown = {lookup: {'x'} for lookup in range(1, 11)}
        outcome = determine(POLICY, exposures, receipts, shown, now=POLICY.review_at)
        self.assertGreater(outcome['lift'], 0)
        self.assertEqual((outcome['decision'], outcome['reason']), ('defer', 'segment_regression'))
        self.assertEqual(outcome['regressing_segments'], ['old-a'])

    def test_late_and_unshown_receipts_are_not_counted(self):
        exposures = self.exposures([('control', 'a'), ('treatment', 'a')])
        receipts = [(1, 'x', POLICY.review_at + 1), (2, 'y', CLOCK + 1)]
        shown = {1: {'x'}, 2: {'x'}}
        outcome = determine(POLICY, exposures, receipts, shown, now=POLICY.review_at)
        self.assertEqual(outcome['late_receipts'], 1)
        self.assertEqual(outcome['arms']['control']['receipts'], 0)
        self.assertEqual(outcome['arms']['treatment']['receipts'], 0)
        self.assertEqual((outcome['decision'], outcome['reason']), ('defer', 'receipts_below_minimum'))


class TestTrialLifecycle(TestCase):
    def setUp(self):
        root = TemporaryDirectory()
        self.addCleanup(root.cleanup)
        self.engine = DiffuserDesk(Path(root.name) / 'trial.sqlite')
        self.engine.publish(DATA['seed'])
        found = probe(['operator', 'buyer-a', 'buyer-b', 'buyer-c', 'planner', 'stocker'])
        self.assertEqual(set(found), {'control', 'treatment'})
        self.actors = found

    def exposure(self, arm):
        return self.engine.lookup(demand(actor=self.actors[arm]))

    def test_switch_after_counted_receipts_on_both_arms(self):
        for arm in ('control', 'treatment'):
            shown = self.exposure(arm)
            outcome = self.engine.feedback({'receipt': f'rcpt-{arm}', 'exposure': shown['request'],
                                            'ref': shown['result'][0]['ref'], 'at': CLOCK + 2})
            self.assertTrue(outcome['counted'])
        trial = self.engine.status()['trial']
        self.assertEqual(trial['state'], 'decided')
        self.assertEqual((trial['decision'], trial['reason']), ('switch', 'lift_and_segments_hold'))
        self.assertEqual(trial['lift'], 0.0)

    def test_late_receipt_does_not_reopen_closed_decision(self):
        control = self.exposure('control')
        treated = self.exposure('treatment')
        self.engine.feedback({'receipt': 'rcpt-control', 'exposure': control['request'],
                              'ref': control['result'][0]['ref'], 'at': CLOCK + 2})
        late = self.engine.feedback({'receipt': 'rcpt-late', 'exposure': treated['request'],
                                     'ref': treated['result'][0]['ref'], 'at': POLICY.review_at + 1})
        self.assertFalse(late['counted'])
        trial = self.engine.status()['trial']
        self.assertEqual((trial['decision'], trial['reason']), ('defer', 'receipts_below_minimum'))
        self.assertEqual(trial['late_receipts'], 1)
        self.assertEqual(trial['arms']['treatment']['receipts'], 0)

    def test_publish_rejects_bad_policy_rows(self):
        change = {'command': 'bad-trial', 'expected': 1, 'reason': '坏策略',
                  'operations': {'recall_trial': [dict(POLICY_ROW, ref='fusion-v3', starts=20050)]}}
        receipt = self.engine.publish(change)
        self.assertEqual([row['code'] for row in receipt['rejected']['recall_trial']],
                         ['overlapping_trial_window'])
