from ..schema import number
from .contracts import applicable


def evaluate_restrictions(frame, policies):
    effective = applicable(frame, policies)
    by_target = {}
    for notice in effective:
        by_target.setdefault(notice.values['target'], []).append(notice)
    for reference, candidate in list(frame.compatible_fittings.items()):
        matches = [*by_target.get(reference, ()), *by_target.get('group:' + candidate.group, ())]
        if not matches:
            continue
        decision = min(matches, key=lambda p: (p.values['mode'] != 'deny', p.lane != frame.demand.scope,
                                                 -p.starts, p.ref))
        if decision.values['mode'] == 'deny':
            frame.reject(reference, 'supplier_batch_hold')
            frame.fit_trace.setdefault('operational_reasons', []).append(decision.values['why'])
        else:
            frame.compatible_fittings[reference] = candidate.vote('vendor_release', decision.weight, release_notice=decision.ref)
    if 'operational_reasons' in frame.fit_trace:
        frame.fit_trace['operational_reasons'] = sorted(set(frame.fit_trace['operational_reasons']))




def check_inspection_gap(record, maximum):
    measured = record.compatibility_specs.get('inspection_gap')
    if measured is None:
        return None
    maximum = number(maximum, 'max_inspection_gap', 0, 1_000_000)

    if measured > maximum:
        return None
    clearance = maximum - measured
    ratio = clearance / (10.0 + clearance)
    return 0.25 * ratio, {'units': 'days', 'observed': measured,
                               'request': maximum, 'constraint': 'max'}



def check_trace_depth(record, minimum):
    measured = record.compatibility_specs.get('trace_depth')
    if measured is None:
        return None
    minimum = number(minimum, 'min_trace_depth', 0, 1_000_000)

    if measured < minimum:
        return None
    clearance = measured - minimum
    ratio = clearance / (2.0 + clearance)
    return 0.3 * ratio, {'units': 'records', 'observed': measured,
                               'request': minimum, 'constraint': 'min'}



def check_approval_horizon(record, minimum):
    measured = record.compatibility_specs.get('approval_horizon')
    if measured is None:
        return None
    minimum = number(minimum, 'install_delay', 0, 1_000_000)

    if measured < minimum:
        return None
    clearance = measured - minimum
    ratio = clearance / (12.0 + clearance)
    return 0.33 * ratio, {'units': 'h', 'observed': measured,
                               'request': minimum, 'constraint': 'min'}



def check_spare_coverage(record, minimum):
    measured = record.compatibility_specs.get('spare_coverage')
    if measured is None:
        return None
    minimum = number(minimum, 'minimum_spares', 0, 1_000_000)

    if measured < minimum:
        return None
    clearance = measured - minimum
    ratio = clearance / (2.0 + clearance)
    return 0.28 * ratio, {'units': '件', 'observed': measured,
                               'request': minimum, 'constraint': 'min'}


def operational_constraints(frame):
    checks = (
        ('max_inspection_gap', check_inspection_gap, 'inspection_gap'),
        ('min_trace_depth', check_trace_depth, 'trace_depth'),
        ('install_delay', check_approval_horizon, 'approval_horizon'),
        ('minimum_spares', check_spare_coverage, 'spare_coverage'),
    )
    filtered = [(field, evaluator, metric, frame.demand.compatibility_specs[field]) for field, evaluator, metric in checks
                if field in frame.demand.compatibility_specs]
    if not filtered:
        return
    for ref, entry in list(frame.compatible_fittings.items()):
        explanations = dict(entry.compatibility_specs.get('criteria', {}))
        credibility = []
        for field, verify, metric, value in filtered:
            admissible = verify(entry, value)
            if admissible is None:
                frame.reject(ref, metric + '_constraint')
                break
            weight, proof = admissible
            explanations[field] = proof | {'field': metric, 'stage': 'parts_approval'}
            credibility.append(weight)
        else:
            frame.compatible_fittings[ref] = entry.vote('parts_approval_measurements', sum(credibility), criteria=explanations)


def assess(frame, policies):
    operational_constraints(frame)
    evaluate_restrictions(frame, policies)
