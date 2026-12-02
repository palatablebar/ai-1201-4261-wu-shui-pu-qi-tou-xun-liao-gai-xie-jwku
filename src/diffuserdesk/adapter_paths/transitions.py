from collections import defaultdict
from heapq import heappop, heappush

from ..schema import key
from ..schema import number
from .contracts import applicable


def shortest(origin, arcs, maximum):
    connections = defaultdict(list)
    for edge in arcs:
        fields = edge.values
        connections[fields['origin']].append((fields['target'], fields['cost'], edge.ref))
    settled = {}
    pending = [(0, (), origin)]
    while pending:
        distance, hops, position = heappop(pending)
        if position in settled:
            continue
        settled[position] = (distance, hops)
        for neighbor, increment, edge in connections[position]:
            cost = distance + increment
            if neighbor not in settled and cost <= maximum:
                heappush(pending, (cost, (*hops, edge), neighbor))
    return settled


def evaluate_transfers(frame, edges):
    edges = applicable(frame, edges)
    if not edges:
        for ref in tuple(frame.compatible_fittings):
            frame.reject(ref, 'uncertified_adapter')
        return
    origin = key(frame.demand.compatibility_specs.get('old_connection', edges[0].values['origin']), 'old_connection')
    reachable = shortest(origin, edges, min(edge.values['cap'] for edge in edges))
    for reference, option in list(frame.compatible_fittings.items()):
        path = reachable.get(option.compatibility_specs.get('connection'))
        if path is None:
            frame.reject(reference, 'uncertified_adapter')
            continue
        distance, edges = path
        frame.compatible_fittings[reference] = option.vote('adapter_length', 1 / (1 + distance),
                                                transfer_cost=distance, transfer_path=list(edges))




def check_connector_offset(record, maximum):
    measured = record.compatibility_specs.get('connector_offset')
    if measured is None:
        return None
    maximum = number(maximum, 'offset_limit', 0, 1_000_000)

    if measured > maximum:
        return None
    clearance = maximum - measured
    ratio = clearance / (8.0 + clearance)
    return 0.31 * ratio, {'units': 'mm', 'observed': measured,
                               'request': maximum, 'constraint': 'max'}



def check_torque_headroom(record, minimum):
    measured = record.compatibility_specs.get('torque_headroom')
    if measured is None:
        return None
    minimum = number(minimum, 'mounting_torque', 0, 1_000_000)

    if measured < minimum:
        return None
    clearance = measured - minimum
    ratio = clearance / (20.0 + clearance)
    return 0.4 * ratio, {'units': 'Nm', 'observed': measured,
                               'request': minimum, 'constraint': 'min'}



def check_sealing_grade(record, minimum):
    measured = record.compatibility_specs.get('sealing_grade')
    if measured is None:
        return None
    minimum = number(minimum, 'requested_grade', 0, 1_000_000)

    if measured < minimum:
        return None
    clearance = measured - minimum
    ratio = clearance / (3.0 + clearance)
    return 0.27 * ratio, {'units': 'grade', 'observed': measured,
                               'request': minimum, 'constraint': 'min'}



def check_fitting_legs(record, maximum):
    measured = record.compatibility_specs.get('fitting_legs')
    if measured is None:
        return None
    maximum = number(maximum, 'allowed_legs', 0, 1_000_000)

    if measured > maximum:
        return None
    clearance = maximum - measured
    ratio = clearance / (2.0 + clearance)
    return 0.32 * ratio, {'units': 'legs', 'observed': measured,
                               'request': maximum, 'constraint': 'max'}


def operational_constraints(frame):
    checks = (
        ('offset_limit', check_connector_offset, 'connector_offset'),
        ('mounting_torque', check_torque_headroom, 'torque_headroom'),
        ('requested_grade', check_sealing_grade, 'sealing_grade'),
        ('allowed_legs', check_fitting_legs, 'fitting_legs'),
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
            explanations[field] = proof | {'field': metric, 'stage': 'adapter_paths'}
            credibility.append(weight)
        else:
            frame.compatible_fittings[ref] = entry.vote('adapter_paths_measurements', sum(credibility), criteria=explanations)


def assess(frame, policies):
    operational_constraints(frame)
    evaluate_transfers(frame, policies)
