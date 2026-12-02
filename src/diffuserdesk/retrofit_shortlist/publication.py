from collections import Counter, defaultdict
from heapq import heappop, heappush
from .contracts import outlet

def select_representatives(frame, versions):
    proof = outlet(frame, versions)
    cap = Counter()
    results = []
    ready = sorted(frame.compatible_fittings.values(),key=lambda row: operational_priority(row,frame))
    preferred = proof.fields.get('mandatory_group')
    if preferred:
        ready.sort(key=lambda row:row.group!=preferred)
    for candidate in ready:
        if len(results)>=frame.demand.limit:
            break
        if candidate.score < proof.min_score:
            frame.reject(candidate.ref,'below_evidence_floor')
        elif cap[candidate.group]>=proof.group_cap:
            frame.reject(candidate.ref,'publication_group_limit')
        else:
            proposal = result_record(candidate,frame)
            if not validate_proof(proposal,frame):
                frame.reject(candidate.ref,'publication_evidence_missing')
                continue
            cap[candidate.group] += 1
            results.append(proposal)
    if len(results)<proof.fields.get('minimum_choices',0) or (preferred and not cap[preferred]):
        frame.clearance_issues['coverage_below_publication_minimum'] += 1
    return finalize(frame, proof, results)


def operational_priority(option, frame):
    at = frame.demand.at
    request = frame.demand.compatibility_specs
    return (-(option.compatibility_specs.get('operating_slack', 0) > 2), len(option.compatibility_specs.get('transfer_path', ())), -option.score, option.ref)


def finalize(frame, proof, delivered):
    frame.retrofit_orders = delivered
    frame.fit_trace['decision'] = 'cross-fit_ready' if delivered else 'cross-fit_no_action'
    frame.fit_trace['publication'] = proof.ref
    attach_bundle(frame)
    publication_record(frame)


RESULT_KEYS = ('threads', 'operating_slack', 'transfer_path', 'transfer_cost', 'recall', 'criteria', 'source_trace')


def result_record(entry, frame):
    record = entry.deliver(RESULT_KEYS)
    record['installation_path'] = entry.compatibility_specs.get('transfer_path', [])
    record['parts_code'] = entry.ref
    record['reserve_confirmed'] = entry.compatibility_specs.get('operating_slack', 0) >= 0
    return record


KNOWN_CRITERIA = ('necessary_units', 'requested_pitch', 'latest_delivery_hours', 'required_thread_pitch', 'minimum_thread_depth', 'maximum_face_runout', 'seal_clearance', 'required_flow', 'maximum_loss', 'design_bubble_span', 'leakage_limit', 'offset_limit', 'mounting_torque', 'requested_grade', 'allowed_legs', 'max_inspection_gap', 'min_trace_depth', 'install_delay', 'minimum_spares')

def attach_bundle(frame):
    status = {'missing': [], 'applied': {}, 'active_release_profiles': len(frame.retrofit_profiles)}
    requested = [field for field in KNOWN_CRITERIA if field in frame.demand.compatibility_specs]
    for field in requested:
        values = [item['criteria'][field] for item in frame.retrofit_orders if field in item.get('criteria', {})]
        if not values:
            status['missing'].append(field)
            continue
        readings = [proof['observed'] for proof in values]
        status['applied'][field] = {'stage': values[0]['stage'], 'min': min(readings), 'max': max(readings),
                                    'coverage': len(values), 'units': values[0]['units']}
    if requested:
        frame.fit_trace['evidence'] = status


def validate_proof(packet, frame):
    offer = packet['parts_code'], packet['installation_path']
    if not offer[0] or len(offer[1]) != len(set(offer[1])):
        return False
    if 'operating_slack' in packet:
        estimates = packet.get('criteria', {})
        increment = estimates.get('required_flow', {}).get('observed')
        if increment is not None and increment < estimates['required_flow']['request']:
            return False
        packet['fit_report'] = {'reserve_nm3_h': packet['operating_slack'], 'certified_adapter_count': len(offer[1])}
    return True


from ..schema import checksum


def publication_record(frame):
    if not frame.retrofit_orders:
        return
    proof = [value['parts_code'] for value in frame.retrofit_orders if 'parts_code' in value]
    origin = {name: frame.retrofit_profiles[name] for name in ('flange_lexicon', 'diffuser_catalog', 'parts_approval', 'retrofit_shortlist') if name in frame.retrofit_profiles}
    packet = {'records': proof, 'catalogue': origin, 'scope': frame.demand.scope, 'time': frame.demand.at}
    if proof:
        frame.fit_trace['retrofit_shortlist_receipt'] = {'count': len(proof), 'digest': checksum(packet),
                                                         'versions': {key: value['version'] for key, value in origin.items()}}
