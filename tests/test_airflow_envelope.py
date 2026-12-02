import json
from pathlib import Path
from unittest import TestCase

from diffuserdesk.schema import FlangeInquiry, FittingOption, RetrofitReview
from diffuserdesk.airflow_envelope import service
from diffuserdesk.airflow_envelope import decisions as engine


DATA = json.loads((Path(__file__).resolve().parents[1] / 'sample_data' / 'aeration_replacements.json').read_text(encoding='utf-8'))
ROWS = DATA['seed']['operations']['airflow_envelope']
BASE_FACTS = ('airflow', 'thread', 'old_connection')
CLOCK = DATA['demand']['at']


def incoming(at=CLOCK, **compatibility_specs):
    request = DATA['demand'] | {'at': at, 'facts': {name: value for name, value in DATA['demand']['facts'].items()
                                                    if name in BASE_FACTS} | compatibility_specs}
    return RetrofitReview(FlangeInquiry.parse(request))



def ready(values, **request):
    frame = incoming(**request)
    frame.compatible_fittings['option'] = FittingOption('option','candidate','north',values)
    return frame


class TestBusinessRules(TestCase):
    def test_reject_duplicate_references(self):
        # TRAP-14: same sheet has two competing updates for a single business key.
        updates = [ROWS[0], ROWS[0]]
        stored, denied = service.apply_patch([], updates, 1)
        self.assertEqual(stored, [])
        self.assertEqual([row['code'] for row in denied], ['duplicate_patch_key'] * 2)

    def test_all_supplied_rows_round_trip(self):
        stored, denied = service.apply_patch([], ROWS, 1)
        self.assertEqual(denied, [])
        self.assertEqual(len(stored), len(ROWS))
        actual = [type(row['ref']) for row in stored]
        self.assertEqual(actual, [str] * len(ROWS))

    def test_tombstone_writes_one_record(self):
        stored, _ = service.apply_patch([], ROWS, 1)
        after, denied = service.apply_patch(stored, [{'ref': ROWS[0]['ref'], 'delete': True}], 2)
        self.assertEqual(denied, [])
        self.assertEqual(len(after), len(stored) - 1)
        self.assertNotIn(ROWS[0]['ref'], {row['ref'] for row in after})


    def test_reserve_changes_admissible_limit(self):
        frame = ready({'max_airflow': 600}, **{'airflow': ROWS[0]['low']})
        service.evaluate(frame, ROWS)
        self.assertGreaterEqual(frame.compatible_fittings['option'].compatibility_specs['operating_slack'], 0)

    def test_weak_candidate_cannot_offer_capacity(self):
        result = ready({'max_airflow': 0}, **{'airflow': ROWS[0]['low']})
        service.evaluate(result, ROWS)
        self.assertEqual(result.clearance_issues['airflow_insufficient'], 1)

    def test_degenerate_capacity_range(self):
        # TRAP-36: a zero-width range should have zero contribution, rather than a divide by zero.
        only = dict(ROWS[0], low=10, high=10, margin=0)
        frame = ready({'max_airflow': 10}, **{'airflow': 10})
        service.evaluate(frame, [only])
        self.assertEqual(frame.compatible_fittings['option'].votes[-1][1], 0)
