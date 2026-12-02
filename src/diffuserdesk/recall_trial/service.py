from collections import Counter
import json

from ..schema import ContractError, active, checksum, encode, key, phrase
from .contracts import TrialPolicy, verify

STAGE = 'recall_trial'


def apply_patch(previous, changes, revision):
    stored = {row['ref']: row for row in previous}
    failed = []
    refs = Counter(row.get('ref') for row in changes if isinstance(row, dict) and isinstance(row.get('ref'), str))
    for position, change in enumerate(changes, 1):
        try:
            if not isinstance(change, dict):
                raise ContractError('invalid_row', 'expected an object')
            reference = key(change.get('ref'), 'ref')
            if refs[reference] > 1:
                raise ContractError('duplicate_patch_key', reference)
            if change.get('delete') is True:
                if change.keys() != {'ref', 'delete'}:
                    raise ContractError('ambiguous_tombstone', reference)
                if reference not in stored:
                    raise ContractError('missing_tombstone', reference)
                del stored[reference]
                continue
            record = TrialPolicy.parse(change)
            verify(record, stored)
            stored[reference] = json.loads(encode(record.dump()))
        except ContractError as rejected:
            failed.append({'row': position, 'code': rejected.code, 'detail': str(rejected)})
    return [stored[ref] for ref in sorted(stored)], failed


def active_policy(policies, at):
    enabled = [row for row in policies if active(row, at)]
    return max(enabled, key=lambda row: (row.starts, row.ref), default=None)


def assign(policy, demand):
    # 分组只取决于询单本身与试验标识，同一询单重试落到同一组。
    material = {'experiment': policy.ref, 'actor': demand.actor, 'scope': demand.scope,
                'query': phrase(demand.query), 'facts': demand.compatibility_specs,
                'thread': demand.thread}
    bucket = int(checksum(material)[:16], 16) / 16 ** 16
    return 'treatment' if bucket < policy.treatment_share else 'control'


def evaluate(frame, source):
    policies = [TrialPolicy.parse(row) for row in source]
    policy = active_policy(policies, frame.demand.at)
    if policy is None or frame.demand.at >= policy.review_at:
        return
    arm = assign(policy, frame.demand)
    epoch = str(policy.review_at)
    if arm == 'treatment':
        frame.internal['fusion'] = policy.fusion
    frame.fit_trace['trial'] = {'experiment': policy.ref, 'arm': arm, 'epoch': epoch}
    frame.fit_trace['allocation'] = (policy.ref, arm, epoch)
