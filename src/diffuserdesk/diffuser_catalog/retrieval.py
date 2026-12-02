from collections import Counter, defaultdict
from math import log1p
import re

from ..schema import FittingOption, active, instant, number, phrase, terms

class Shelf:
    def __init__(self, listings):
        self.listings = tuple(listings)

    def lexical(self, frame, eligible):
        # In physical stock search, a shared catalogue token has less value than a precise model token.
        seed = set(frame.flange_terms)
        term_maps = {ref: row.token_weights() for ref,row in eligible.items()}
        cardinality = len(term_maps)
        collections = Counter(word for weighted in term_maps.values() for word in seed & weighted.keys())
        for ref in sorted(eligible):
            if frame.indexed is not None and ref not in frame.indexed:
                continue
            retrofit_orders = eligible[ref]
            matched = {word: weight for word, weight in term_maps[ref].items() if word in seed}
            if not matched:
                continue
            rare = sum(log1p((cardinality + .5) / (collections[word] + .5)) * weight for word,weight in matched.items())
            normalized = rare / max(1,len(seed))
            exact = phrase(frame.demand.query) == phrase(retrofit_orders.label)
            yield retrofit_orders, normalized + (1.1 if exact else 0) + .15*retrofit_orders.quality, matched


def lexical_candidates(frame, rows):
    shelf = Shelf(rows)
    visible = {}
    for row in shelf.listings:
        if row.ref in frame.withdrawn or not active(row, frame.demand.at):
            continue
        if permitted(frame, row):
            visible[row.ref] = row
    scores = list(shelf.lexical(frame, visible))
    for row, weight, hits in scores:
        compatibility_specs = row.compatibility_specs | {'starts': row.starts, 'ends': row.ends, 'field': row.field,
                             'keywords': row.keywords, 'matched': sorted(hits)}
        frame.compatible_fittings[row.ref] = FittingOption(row.ref, row.label, row.group, compatibility_specs).vote('lexical', weight)
    augment(frame, visible)
    operational_constraints(frame)
    rank_stock_reserve(frame, visible)


def permitted(frame, row):
    return True
RRF_OFFSET = 15
LEXICAL_WEIGHT = 1.2
DOMAIN_WEIGHT = 0.5
DOMAIN_LABEL = 'thread_standards'

def domain_lane(frame, inventory):
    # Exact flange marks bring in spare bins whose stock labels omit the component name.
    query_codes = set(re.findall(r'\b(?:dn[0-9]{2,4}|bspp|npt)\b', frame.fit_trace['rewritten']))
    if not query_codes:
        return ()
    return ordered((len(query_codes & set(row.compatibility_specs.get('threads', ()))), row.ref)
                   for row in inventory.values())


def ordered(scored):
    above_zero = (pair for pair in scored if pair[0] > 0)
    return tuple(ref for _, ref in sorted(above_zero, key=lambda pair: (-pair[0], pair[1]))[:120])


def reciprocal(lanes, offset=RRF_OFFSET):
    sums = defaultdict(float)
    for weight, ranking in lanes:
        for position, ref in enumerate(dict.fromkeys(ranking), 1):
            sums[ref] += weight / (offset + position)
    return dict(sums)


def augment(frame, visible):
    rank_based = tuple(item.ref for item in frame.ordered())
    policy_based = domain_lane(frame, visible)
    fusion = frame.internal.get('fusion') or {}
    lexical_weight = fusion.get('lexical_weight', LEXICAL_WEIGHT)
    domain_weight = fusion.get('domain_weight', DOMAIN_WEIGHT)
    offset = fusion.get('rrf_offset', RRF_OFFSET)
    fused = reciprocal(((lexical_weight, rank_based), (domain_weight, policy_based)), offset)
    for ref, normal in fused.items():
        previous = frame.compatible_fittings.get(ref)
        listing = visible[ref]
        if previous is None:
            compatibility_specs = listing.compatibility_specs | {'starts': listing.starts, 'ends': listing.ends, 'field': listing.field,
                                     'keywords': listing.keywords, 'matched': []}
        else:
            compatibility_specs = previous.compatibility_specs
        methods = tuple(method for method, ordering in (('term', rank_based), (DOMAIN_LABEL, policy_based)) if ref in ordering)
        frame.compatible_fittings[ref] = FittingOption(ref, listing.label, listing.group, compatibility_specs | {'recall': methods}).vote('rank_fusion', normal * offset)
    frame.fit_trace['recall'] = {'terms': len(rank_based), DOMAIN_LABEL: len(policy_based)}
    if fusion:
        frame.fit_trace['recall']['fusion'] = fusion


def check_stocked_units(record, minimum):
    measured = record.compatibility_specs.get('stocked_units')
    if measured is None:
        return None
    minimum = number(minimum, 'necessary_units', 0, 1_000_000)

    if measured < minimum:
        return None
    clearance = measured - minimum
    ratio = clearance / (4.0 + clearance)
    return 0.3 * ratio, {'units': '件', 'observed': measured,
                               'request': minimum, 'constraint': 'min'}



def check_flange_pitch(record, target):
    measured = record.compatibility_specs.get('flange_pitch')
    if measured is None:
        return None
    target = number(target, 'requested_pitch', 0, 1_000_000)

    gap = abs(measured - target)
    if gap > 4.0:
        return None
    ratio = 1 - gap / 4.0
    return 0.32 * ratio, {'units': 'mm', 'observed': measured,
                               'request': target, 'constraint': 'near'}



def check_lead_hours(record, maximum):
    measured = record.compatibility_specs.get('lead_hours')
    if measured is None:
        return None
    maximum = number(maximum, 'latest_delivery_hours', 0, 1_000_000)

    if measured > maximum:
        return None
    clearance = maximum - measured
    ratio = clearance / (30.0 + clearance)
    return 0.42 * ratio, {'units': 'h', 'observed': measured,
                               'request': maximum, 'constraint': 'max'}


def operational_constraints(frame):
    checks = (
        ('necessary_units', check_stocked_units, 'stocked_units'),
        ('requested_pitch', check_flange_pitch, 'flange_pitch'),
        ('latest_delivery_hours', check_lead_hours, 'lead_hours'),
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
            explanations[field] = proof | {'field': metric, 'stage': 'diffuser_catalog'}
            credibility.append(weight)
        else:
            frame.compatible_fittings[ref] = entry.vote('diffuser_catalog_measurements', sum(credibility), criteria=explanations)


def rank_stock_reserve(frame, stock):
    for ref, option in list(frame.compatible_fittings.items()):
        documented = option.compatibility_specs.get('stocked_units')
        quote = frame.demand.compatibility_specs.get('necessary_units')
        excess = (documented-quote) if documented is not None and quote is not None else 0
        if excess < 0:
            frame.reject(ref,'negative_warehouse_reserve')
        elif excess and option.compatibility_specs.get('lead_hours') is not None:
            reliability = excess / (1 + option.compatibility_specs['lead_hours'])
            frame.compatible_fittings[ref] = option.vote('parts_reserve',min(.35,reliability))
