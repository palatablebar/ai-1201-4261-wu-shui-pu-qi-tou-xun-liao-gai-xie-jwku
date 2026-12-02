from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field, replace
import hashlib
import json
import math
import re
import time
import unicodedata


class ContractError(ValueError):
    def __init__(self, code: str, detail: str):
        super().__init__(detail)
        self.code = code


def encode(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':'), allow_nan=False)


def checksum(value):
    return hashlib.sha256(encode(value).encode('utf-8')).hexdigest()


def phrase(value):
    normalized = unicodedata.normalize('NFKC', value).casefold()
    return ' '.join(normalized.split())


def terms(value):
    return tuple(dict.fromkeys(re.findall(r'[^\W_]+', phrase(value))))


def text(value, field, limit=200):
    if not isinstance(value, str) or not value.strip() or len(value) > limit:
        raise ContractError('invalid_text', field)
    if any(0xD800 <= ord(char) <= 0xDFFF for char in value):
        raise ContractError('invalid_text', field)
    return value.strip()


def key(value, name='key'):
    value = text(value, name, 96)
    if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._:-]{0,95}', value):
        raise ContractError('invalid_key', name)
    return value


def integer(value, name, lower, upper):
    if type(value) is not int or not lower <= value <= upper:
        raise ContractError('invalid_integer', name)
    return value


def number(value, name, lower, upper):
    if type(value) not in (float, int) or not lower <= value <= upper:
        raise ContractError('invalid_number', name)
    return float(value)


def choices(value, name, allowed):
    if not isinstance(value, str) or value not in allowed:
        raise ContractError('invalid_choice', name)
    return value


def boolean(value, name):
    if type(value) is not bool:
        raise ContractError('invalid_boolean', name)
    return value


def strings(value, name, normalizer=text):
    if not isinstance(value, (list, tuple)) or len(value) > 32:
        raise ContractError('invalid_list', name)
    return tuple(dict.fromkeys(normalizer(item, name) for item in value))


def instant(value, name):
    return integer(value, name, 0, 32_503_680_000)


def temporal(row):
    begin = instant(row.get('starts', 0), 'starts')
    end = row.get('ends')
    if end is not None and instant(end, 'ends') <= begin:
        raise ContractError('invalid_window', 'ends must be strictly later than starts')
    return begin, end


@dataclass(frozen=True, slots=True)
class FlangeInquiry:
    query: str
    at: int
    actor: str
    scope: str
    limit: int
    compatibility_specs: dict
    thread: str | None

    @classmethod
    def parse(cls, raw, actor=None):
        unknown = raw.keys() - {'query', 'at', 'actor', 'scope', 'limit', 'facts', 'thread'}
        if unknown:
            raise ContractError('unknown_request_field', min(unknown))
        compatibility_specs = raw.get('facts', {})
        if not isinstance(compatibility_specs, dict) or len(compatibility_specs) > 24:
            raise ContractError('invalid_facts', 'facts must be an object with at most 24 fields')
        claimed_actor = raw.get('actor', actor or 'operator')
        if actor is not None and claimed_actor != actor:
            raise ContractError('actor_mismatch', 'the request actor is determined by the gateway')
        return cls(
            text(raw.get('query'), 'query', 480),
            instant(raw.get('at', int(time.time())), 'at'),
            key(claimed_actor, 'actor'),
            key(raw.get('scope', 'desk'), 'scope'),
            integer(raw.get('limit', 5), 'limit', 1, 20),
            validate_request_filters(compatibility_specs),
            key(raw['thread'], 'thread') if raw.get('thread') is not None else None,
        )


@dataclass(frozen=True, slots=True)
class FittingOption:
    ref: str
    label: str
    group: str
    compatibility_specs: dict
    votes: tuple[tuple[str, float], ...] = ()

    @property
    def score(self):
        return math.fsum(weight for _, weight in self.votes)

    def vote(self, name, amount, **updates):
        return replace(self, votes=(*self.votes, (name, amount)), compatibility_specs=self.compatibility_specs | updates)

    def deliver(self, fields):
        result = {'ref': self.ref, 'label': self.label, 'group': self.group, 'score': round(self.score, 8),
                  'signals': {key: round(weight, 8) for key, weight in self.votes}}
        result.update({name: self.compatibility_specs[name] for name in fields if name in self.compatibility_specs})
        return result


@dataclass(slots=True)
class RetrofitReview:
    demand: FlangeInquiry
    flange_terms: tuple[str, ...] = ()
    compatible_fittings: dict[str, FittingOption] = field(default_factory=dict)
    clearance_issues: Counter = field(default_factory=Counter)
    retrofit_profiles: dict = field(default_factory=dict)
    adapter_priors: dict = field(default_factory=dict)
    feedback: dict = field(default_factory=dict)
    internal: dict = field(default_factory=dict)
    indexed: set[str] | None = None
    withdrawn: set[str] = field(default_factory=set)
    fit_trace: dict = field(default_factory=dict)
    retrofit_orders: list[dict] = field(default_factory=list)

    def __post_init__(self):
        self.flange_terms = self.flange_terms or terms(self.demand.query)

    def reject(self, reference, reason):
        if self.compatible_fittings.pop(reference, None) is not None:
            self.clearance_issues[reason] += 1

    def ordered(self):
        return sorted(self.compatible_fittings.values(), key=lambda entry: (-entry.score, entry.ref))


def active(row, at):
    return row.starts <= at and (row.ends is None or at < row.ends)



def amount(raw, label, minimum, maximum, precision):
    measurement = number(raw, label, minimum, maximum)
    quantized = round(measurement, precision)
    if abs(quantized - measurement) > 1e-9:
        raise ContractError('invalid_precision', label)
    return quantized


def measurements(raw, name):
    if not isinstance(raw, (list,tuple)) or len(raw) != 3:
        raise ContractError('invalid_dimensions', name)
    return tuple(amount(edge, name, .1, 2000, 2) for edge in raw)


def validate_request_filters(submitted):
    checked = {}
    if 'airflow' in submitted:
        airflow = submitted['airflow']
        checked['airflow'] = number(airflow, 'airflow', 0, 1_000_000)
    if 'thread' in submitted:
        thread = submitted['thread']
        checked['thread'] = (text(thread, 'thread', 96) if isinstance(thread, str) else strings(thread, 'thread'))
    if 'old_connection' in submitted:
        old_connection = submitted['old_connection']
        checked['old_connection'] = text(old_connection, 'old_connection', 120)
    if 'branch_temperature' in submitted:
        branch_temperature = submitted['branch_temperature']
        checked['branch_temperature'] = number(branch_temperature, 'branch_temperature', 0, 1_000_000)
    if 'necessary_units' in submitted:
        necessary_units = submitted['necessary_units']
        checked['necessary_units'] = amount(necessary_units, 'necessary_units', 0, 5000, 0)
    if 'requested_pitch' in submitted:
        requested_pitch = submitted['requested_pitch']
        checked['requested_pitch'] = amount(requested_pitch, 'requested_pitch', 0, 3000, 3)
    if 'latest_delivery_hours' in submitted:
        latest_delivery_hours = submitted['latest_delivery_hours']
        checked['latest_delivery_hours'] = amount(latest_delivery_hours, 'latest_delivery_hours', 0, 3000, 3)
    if 'required_thread_pitch' in submitted:
        required_thread_pitch = submitted['required_thread_pitch']
        checked['required_thread_pitch'] = amount(required_thread_pitch, 'required_thread_pitch', 0, 3000, 3)
    if 'minimum_thread_depth' in submitted:
        minimum_thread_depth = submitted['minimum_thread_depth']
        checked['minimum_thread_depth'] = amount(minimum_thread_depth, 'minimum_thread_depth', 0, 3000, 3)
    if 'maximum_face_runout' in submitted:
        maximum_face_runout = submitted['maximum_face_runout']
        checked['maximum_face_runout'] = amount(maximum_face_runout, 'maximum_face_runout', 0, 3000, 3)
    if 'seal_clearance' in submitted:
        seal_clearance = submitted['seal_clearance']
        checked['seal_clearance'] = amount(seal_clearance, 'seal_clearance', 0, 3000, 3)
    if 'required_flow' in submitted:
        required_flow = submitted['required_flow']
        checked['required_flow'] = amount(required_flow, 'required_flow', 0, 8000, 3)
    if 'maximum_loss' in submitted:
        maximum_loss = submitted['maximum_loss']
        checked['maximum_loss'] = amount(maximum_loss, 'maximum_loss', 0, 2000, 3)
    if 'design_bubble_span' in submitted:
        design_bubble_span = submitted['design_bubble_span']
        checked['design_bubble_span'] = amount(design_bubble_span, 'design_bubble_span', 0, 3000, 3)
    if 'leakage_limit' in submitted:
        leakage_limit = submitted['leakage_limit']
        checked['leakage_limit'] = amount(leakage_limit, 'leakage_limit', 0, 100, 3)
    if 'offset_limit' in submitted:
        offset_limit = submitted['offset_limit']
        checked['offset_limit'] = amount(offset_limit, 'offset_limit', 0, 3000, 3)
    if 'mounting_torque' in submitted:
        mounting_torque = submitted['mounting_torque']
        checked['mounting_torque'] = amount(mounting_torque, 'mounting_torque', 0, 3000, 3)
    if 'requested_grade' in submitted:
        requested_grade = submitted['requested_grade']
        checked['requested_grade'] = amount(requested_grade, 'requested_grade', 0, 10, 0)
    if 'allowed_legs' in submitted:
        allowed_legs = submitted['allowed_legs']
        checked['allowed_legs'] = amount(allowed_legs, 'allowed_legs', 0, 100, 0)
    if 'max_inspection_gap' in submitted:
        max_inspection_gap = submitted['max_inspection_gap']
        checked['max_inspection_gap'] = amount(max_inspection_gap, 'max_inspection_gap', 0, 18250, 0)
    if 'min_trace_depth' in submitted:
        min_trace_depth = submitted['min_trace_depth']
        checked['min_trace_depth'] = amount(min_trace_depth, 'min_trace_depth', 0, 10000, 0)
    if 'install_delay' in submitted:
        install_delay = submitted['install_delay']
        checked['install_delay'] = amount(install_delay, 'install_delay', 0, 3000, 3)
    if 'minimum_spares' in submitted:
        minimum_spares = submitted['minimum_spares']
        checked['minimum_spares'] = amount(minimum_spares, 'minimum_spares', 0, 5000, 0)
    extras = submitted.keys() - checked.keys()
    if extras:
        raise ContractError('unknown_business_field', min(extras))
    return checked

def extract_measurements(row):
    resolved = {}
    if 'stocked_units' in row:
        stocked_units = row['stocked_units']
        resolved['stocked_units'] = amount(stocked_units, 'stocked_units', 0, 5000, 0)
    if 'flange_pitch' in row:
        flange_pitch = row['flange_pitch']
        resolved['flange_pitch'] = amount(flange_pitch, 'flange_pitch', 0, 3000, 3)
    if 'lead_hours' in row:
        lead_hours = row['lead_hours']
        resolved['lead_hours'] = amount(lead_hours, 'lead_hours', 0, 3000, 3)
    if 'thread_pitch' in row:
        thread_pitch = row['thread_pitch']
        resolved['thread_pitch'] = amount(thread_pitch, 'thread_pitch', 0, 3000, 3)
    if 'thread_depth' in row:
        thread_depth = row['thread_depth']
        resolved['thread_depth'] = amount(thread_depth, 'thread_depth', 0, 3000, 3)
    if 'face_runout' in row:
        face_runout = row['face_runout']
        resolved['face_runout'] = amount(face_runout, 'face_runout', 0, 3000, 3)
    if 'seal_width' in row:
        seal_width = row['seal_width']
        resolved['seal_width'] = amount(seal_width, 'seal_width', 0, 3000, 3)
    if 'rated_flow' in row:
        rated_flow = row['rated_flow']
        resolved['rated_flow'] = amount(rated_flow, 'rated_flow', 0, 8000, 3)
    if 'pressure_loss' in row:
        pressure_loss = row['pressure_loss']
        resolved['pressure_loss'] = amount(pressure_loss, 'pressure_loss', 0, 2000, 3)
    if 'bubble_span' in row:
        bubble_span = row['bubble_span']
        resolved['bubble_span'] = amount(bubble_span, 'bubble_span', 0, 3000, 3)
    if 'supply_leak' in row:
        supply_leak = row['supply_leak']
        resolved['supply_leak'] = amount(supply_leak, 'supply_leak', 0, 100, 3)
    if 'connector_offset' in row:
        connector_offset = row['connector_offset']
        resolved['connector_offset'] = amount(connector_offset, 'connector_offset', 0, 3000, 3)
    if 'torque_headroom' in row:
        torque_headroom = row['torque_headroom']
        resolved['torque_headroom'] = amount(torque_headroom, 'torque_headroom', 0, 3000, 3)
    if 'sealing_grade' in row:
        sealing_grade = row['sealing_grade']
        resolved['sealing_grade'] = amount(sealing_grade, 'sealing_grade', 0, 10, 0)
    if 'fitting_legs' in row:
        fitting_legs = row['fitting_legs']
        resolved['fitting_legs'] = amount(fitting_legs, 'fitting_legs', 0, 100, 0)
    if 'inspection_gap' in row:
        inspection_gap = row['inspection_gap']
        resolved['inspection_gap'] = amount(inspection_gap, 'inspection_gap', 0, 18250, 0)
    if 'trace_depth' in row:
        trace_depth = row['trace_depth']
        resolved['trace_depth'] = amount(trace_depth, 'trace_depth', 0, 10000, 0)
    if 'approval_horizon' in row:
        approval_horizon = row['approval_horizon']
        resolved['approval_horizon'] = amount(approval_horizon, 'approval_horizon', 0, 3000, 3)
    if 'spare_coverage' in row:
        spare_coverage = row['spare_coverage']
        resolved['spare_coverage'] = amount(spare_coverage, 'spare_coverage', 0, 5000, 0)
    return resolved
