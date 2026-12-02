from ..schema import number
from ..schema import number
from .contracts import applicable


def evaluate_capacity(frame, policies):
    valid = applicable(frame, policies)
    if not valid:
        return
    sizing = valid[0]
    lower, upper = (sizing.values[k] for k in ('low', 'high'))
    desired = number(frame.demand.compatibility_specs.get('airflow', lower), 'airflow', 0, 1_000_000)
    allowance = desired * (1 + sizing.values['margin'])
    if desired < lower or allowance > upper:
        for reference in tuple(frame.compatible_fittings):
            frame.reject(reference, 'airflow_insufficient')
        return
    width = upper - lower
    for reference, choice in list(frame.compatible_fittings.items()):
        ceiling = choice.compatibility_specs.get('max_airflow')
        if ceiling is None or min(ceiling, upper) < allowance:
            frame.reject(reference, 'airflow_insufficient')
            continue
        slack = min(ceiling, upper) - allowance
        normalized = slack / width if width else 0.
        frame.compatible_fittings[reference] = choice.vote('airflow_reserve', sizing.weight * normalized,
                                               operating_slack=round(slack, 4))




def check_rated_flow(record, minimum):
    measured = record.compatibility_specs.get('rated_flow')
    if measured is None:
        return None
    minimum = number(minimum, 'required_flow', 0, 1_000_000)

    if measured < minimum:
        return None
    clearance = measured - minimum
    ratio = clearance / (4.0 + clearance)
    return 0.36 * ratio, {'units': 'Nm3/h', 'observed': measured,
                               'request': minimum, 'constraint': 'min'}



def check_pressure_loss(record, maximum):
    measured = record.compatibility_specs.get('pressure_loss')
    if measured is None:
        return None
    maximum = number(maximum, 'maximum_loss', 0, 1_000_000)

    if measured > maximum:
        return None
    clearance = maximum - measured
    ratio = clearance / (14.0 + clearance)
    return 0.4 * ratio, {'units': 'kPa', 'observed': measured,
                               'request': maximum, 'constraint': 'max'}



def check_bubble_span(record, target):
    measured = record.compatibility_specs.get('bubble_span')
    if measured is None:
        return None
    target = number(target, 'design_bubble_span', 0, 1_000_000)

    gap = abs(measured - target)
    if gap > 1.5:
        return None
    ratio = 1 - gap / 1.5
    return 0.24 * ratio, {'units': 'mm', 'observed': measured,
                               'request': target, 'constraint': 'near'}



def check_supply_leak(record, maximum):
    measured = record.compatibility_specs.get('supply_leak')
    if measured is None:
        return None
    maximum = number(maximum, 'leakage_limit', 0, 1_000_000)

    if measured > maximum:
        return None
    clearance = maximum - measured
    ratio = clearance / (1.1 + clearance)
    return 0.31 * ratio, {'units': 'percent', 'observed': measured,
                               'request': maximum, 'constraint': 'max'}


def operational_constraints(frame):
    checks = (
        ('required_flow', check_rated_flow, 'rated_flow'),
        ('maximum_loss', check_pressure_loss, 'pressure_loss'),
        ('design_bubble_span', check_bubble_span, 'bubble_span'),
        ('leakage_limit', check_supply_leak, 'supply_leak'),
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
            explanations[field] = proof | {'field': metric, 'stage': 'airflow_envelope'}
            credibility.append(weight)
        else:
            frame.compatible_fittings[ref] = entry.vote('airflow_envelope_measurements', sum(credibility), criteria=explanations)


def assess(frame, policies):
    operational_constraints(frame)
    evaluate_capacity(frame, policies)
