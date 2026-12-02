import json
from pathlib import Path
from unittest import TestCase

from diffuserdesk.schema import FlangeInquiry, FittingOption, RetrofitReview
from diffuserdesk.thread_standards import service
from diffuserdesk.thread_standards import decisions as engine


DATA = json.loads((Path(__file__).resolve().parents[1] / 'sample_data' / 'aeration_replacements.json').read_text(encoding='utf-8'))
ROWS = DATA['seed']['operations']['thread_standards']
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


    def test_accepts_compatible_class(self):
        frame = ready({'threads': ROWS[0]['requires']})
        service.evaluate(frame, ROWS)
        self.assertEqual(frame.compatible_fittings['option'].compatibility_specs['eligibility'], sorted(ROWS[0]['requires']))

    def test_missing_custody_is_not_approximate(self):
        frame = ready({'threads': ['elsewhere']})
        service.evaluate(frame, ROWS)
        self.assertEqual(frame.clearance_issues['thread_incompatible'], 1)

    def test_fails_closed_for_an_unknown_class(self):
        result = ready({}, **{'thread': ['unregistered']})
        service.evaluate(result, ROWS)
        self.assertNotIn('option', result.compatible_fittings)
