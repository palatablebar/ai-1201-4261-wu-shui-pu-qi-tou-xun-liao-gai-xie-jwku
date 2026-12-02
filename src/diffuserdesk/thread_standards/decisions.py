from ..schema import phrase, strings, text
from ..schema import number
from .contracts import applicable


def evaluate_eligibility(frame, policies):
    settings = applicable(frame, policies)
    if not settings:
        return
    retrofit_orders = settings[0]
    for reference, entry in list(frame.compatible_fittings.items()):
        offered = set(retrofit_orders.values['offers'])
        defaults = retrofit_orders.values['requires']
        requested = frame.demand.compatibility_specs.get('thread', defaults)
        if isinstance(requested, str):
            requested = (requested,)
        needed = set(strings(requested, 'thread', lambda value, name: phrase(text(value, name))))
        supported = set(entry.compatibility_specs.get('threads', ())) & offered
        absent = sorted(needed - supported)
        if absent:
            if supported or not retrofit_orders.values['unknown']:
                frame.reject(reference, 'thread_incompatible')
                continue
            frame.clearance_issues['unverified_capability'] += 1
        points = len(needed & supported) / max(1, len(needed))
        frame.compatible_fittings[reference] = entry.vote('thread_clearance', points * retrofit_orders.weight,
                                              eligibility=sorted(needed & supported))




def check_thread_pitch(record, target):
    measured = record.compatibility_specs.get('thread_pitch')
    if measured is None:
        return None
    target = number(target, 'required_thread_pitch', 0, 1_000_000)

    gap = abs(measured - target)
    if gap > 1.0:
        return None
    ratio = 1 - gap / 1.0
    return 0.4 * ratio, {'units': 'mm', 'observed': measured,
                               'request': target, 'constraint': 'near'}



def check_thread_depth(record, minimum):
    measured = record.compatibility_specs.get('thread_depth')
    if measured is None:
        return None
    minimum = number(minimum, 'minimum_thread_depth', 0, 1_000_000)

    if measured < minimum:
        return None
    clearance = measured - minimum
    ratio = clearance / (5.0 + clearance)
    return 0.32 * ratio, {'units': 'mm', 'observed': measured,
                               'request': minimum, 'constraint': 'min'}



def check_face_runout(record, maximum):
    measured = record.compatibility_specs.get('face_runout')
    if measured is None:
        return None
    maximum = number(maximum, 'maximum_face_runout', 0, 1_000_000)

    if measured > maximum:
        return None
    clearance = maximum - measured
    ratio = clearance / (1.0 + clearance)
    return 0.25 * ratio, {'units': 'mm', 'observed': measured,
                               'request': maximum, 'constraint': 'max'}



def check_seal_width(record, target):
    measured = record.compatibility_specs.get('seal_width')
    if measured is None:
        return None
    target = number(target, 'seal_clearance', 0, 1_000_000)

    gap = abs(measured - target)
    if gap > 1.2:
        return None
    ratio = 1 - gap / 1.2
    return 0.35 * ratio, {'units': 'mm', 'observed': measured,
                               'request': target, 'constraint': 'near'}


def operational_constraints(frame):
    checks = (
        ('required_thread_pitch', check_thread_pitch, 'thread_pitch'),
        ('minimum_thread_depth', check_thread_depth, 'thread_depth'),
        ('maximum_face_runout', check_face_runout, 'face_runout'),
        ('seal_clearance', check_seal_width, 'seal_width'),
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
            explanations[field] = proof | {'field': metric, 'stage': 'thread_standards'}
            credibility.append(weight)
        else:
            frame.compatible_fittings[ref] = entry.vote('thread_standards_measurements', sum(credibility), criteria=explanations)


def assess(frame, policies):
    operational_constraints(frame)
    evaluate_eligibility(frame, policies)
