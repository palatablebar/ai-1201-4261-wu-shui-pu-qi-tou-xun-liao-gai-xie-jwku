ARMS = ('control', 'treatment')
UNSEGMENTED = '(none)'


def rate(receipts, exposures):
    return round(receipts / exposures, 8) if exposures else None


def tally(exposures, counted, arms_of):
    per_arm = {}
    for arm in ARMS:
        shown_to = [lookup for lookup in exposures if arms_of[lookup] == arm]
        installed = [pair for pair in counted if pair[0] in exposures and arms_of[pair[0]] == arm]
        per_arm[arm] = {'exposures': len(shown_to), 'receipts': len(installed),
                        'install_rate': rate(len(installed), len(shown_to))}
    return per_arm


def determine(policy, exposures, receipts, shown, now):
    """评审切换判定。

    exposures: (lookup, arm, segment, search_at) 序列；receipts: (exposure, ref, recorded_at)；
    shown: {lookup: {ref, ...}}。只统计 recorded_at 不晚于 review_at 且料号实际展示过的回执；
    晚到回执记入 late_receipts，不参与已截止的判定。
    """
    windowed = [tuple(row) for row in exposures if row[3] <= policy.review_at]
    arms_of = {row[0]: row[1] for row in windowed}
    segment_of = {row[0]: (row[2] or UNSEGMENTED) for row in windowed}
    counted = []
    late = 0
    for exposure, ref, recorded_at in receipts:
        if exposure not in arms_of:
            continue
        if recorded_at > policy.review_at:
            late += 1
        elif ref in shown.get(exposure, ()):
            counted.append((exposure, ref))
    arms = tally({row[0] for row in windowed}, counted, arms_of)
    segments = {}
    for segment in sorted(set(segment_of.values())):
        members = {lookup for lookup in arms_of if segment_of[lookup] == segment}
        per_arm = tally(members, counted, arms_of)
        entry = dict(per_arm)
        if all(per_arm[arm]['exposures'] for arm in ARMS):
            entry['lift'] = round(per_arm['treatment']['install_rate'] - per_arm['control']['install_rate'], 8)
        else:
            entry['lift'] = None
        segments[segment] = entry
    lift = None
    if all(arms[arm]['install_rate'] is not None for arm in ARMS):
        lift = round(arms['treatment']['install_rate'] - arms['control']['install_rate'], 8)
    decided = now >= policy.review_at
    decision = reason = None
    regressing = []
    if decided:
        if any(arms[arm]['exposures'] == 0 or arms[arm]['receipts'] < policy.min_receipts for arm in ARMS):
            decision, reason = 'defer', 'receipts_below_minimum'
        elif lift < policy.min_lift:
            decision, reason = 'defer', 'lift_below_threshold'
        else:
            regressing = [segment for segment, entry in segments.items()
                          if entry['lift'] is not None and entry['lift'] < -policy.segment_drop]
            if regressing:
                decision, reason = 'defer', 'segment_regression'
            else:
                decision, reason = 'switch', 'lift_and_segments_hold'
    return {'experiment': policy.ref, 'review_at': policy.review_at,
            'state': 'decided' if decided else 'collecting',
            'decision': decision, 'reason': reason,
            'arms': arms, 'lift': lift, 'segments': segments,
            'regressing_segments': regressing, 'late_receipts': late,
            'thresholds': {'min_receipts': policy.min_receipts, 'min_lift': policy.min_lift,
                           'segment_drop': policy.segment_drop}}
