from collections import defaultdict
from dataclasses import dataclass
from math import log1p

from ..schema import ContractError, amount, extract_measurements, instant, integer, key, number, phrase, strings, temporal, terms, text


@dataclass(frozen=True, slots=True)
class DiffuserStock:
    ref: str
    label: str
    group: str
    field: str
    keywords: tuple[str, ...]
    starts: int
    ends: int | None
    quality: float
    compatibility_specs: dict

    @classmethod
    def parse(cls, row):
        row = append_supplier_record(row)
        unexpected = row.keys() - {'ref', 'label', 'group', 'field', 'keywords', 'starts', 'ends', 'quality'} - ROW_FIELDS.keys()
        if unexpected:
            raise ContractError('unknown_listing_field', min(unexpected))
        starts, ends = temporal(row)
        label = text(row.get('label'), 'label', 160)
        field = text(row.get('field', label), 'field', 700)
        keywords = strings(row.get('keywords', []), 'keywords', lambda v, n: phrase(text(v, n)))
        compatibility_specs = {name: check(row[name], name) for name, check in ROW_FIELDS.items() if name in row}
        compatibility_specs.update(extract_measurements(row))
        missing = REQUIRED - compatibility_specs.keys()
        if missing:
            raise ContractError('missing_listing_field', min(missing))
        return cls(key(row.get('ref'), 'ref'), label, key(row.get('group'), 'group'), field, keywords,
                   starts, ends, number(row.get('quality', .5), 'quality', 0, 1), compatibility_specs)

    def dump(self):
        return dict(ref=self.ref, label=self.label, group=self.group, field=self.field, keywords=list(self.keywords),
                    starts=self.starts, ends=self.ends, quality=self.quality, **self.compatibility_specs)

    def token_weights(self):
        exact = terms(self.label)
        alias = {token for field in self.keywords for token in terms(field)}
        notes = set(terms(self.field))
        weighted = {token: .35 for token in notes}
        weighted.update({token: 1.15 for token in alias})
        weighted.update({token: 2.0 for token in exact})
        return weighted


def string_tags(value, name):
    return strings(value, name, lambda part, field: phrase(text(part, field, 72)))

ROW_FIELDS = {
    'source_trace': lambda value, name: validate_supplier_trace(value, name),
    'search_hint': string_tags,
    'location_code': key,
    'display_note': key,
    'queue_depth': lambda value, name: integer(value, name, 0, 86_400),
    'available_units': lambda value, name: integer(value, name, 0, 86_400),
    'received_at': instant,
    'source_marker': key,
    'secondary_aliases': string_tags,
    'threads': string_tags,
    'max_airflow': lambda value, name: number(value, name, 0, 1_000_000),
    'connection': key,
    'stocked_units': lambda value, name: number(value, name, 0, 1_000_000),
    'flange_pitch': lambda value, name: number(value, name, 0, 1_000_000),
    'lead_hours': lambda value, name: number(value, name, 0, 1_000_000),
    'thread_pitch': lambda value, name: number(value, name, 0, 1_000_000),
    'thread_depth': lambda value, name: number(value, name, 0, 1_000_000),
    'face_runout': lambda value, name: number(value, name, 0, 1_000_000),
    'seal_width': lambda value, name: number(value, name, 0, 1_000_000),
    'rated_flow': lambda value, name: number(value, name, 0, 1_000_000),
    'pressure_loss': lambda value, name: number(value, name, 0, 1_000_000),
    'bubble_span': lambda value, name: number(value, name, 0, 1_000_000),
    'supply_leak': lambda value, name: number(value, name, 0, 1_000_000),
    'connector_offset': lambda value, name: number(value, name, 0, 1_000_000),
    'torque_headroom': lambda value, name: number(value, name, 0, 1_000_000),
    'sealing_grade': lambda value, name: number(value, name, 0, 1_000_000),
    'fitting_legs': lambda value, name: number(value, name, 0, 1_000_000),
    'inspection_gap': lambda value, name: number(value, name, 0, 1_000_000),
    'trace_depth': lambda value, name: number(value, name, 0, 1_000_000),
    'approval_horizon': lambda value, name: number(value, name, 0, 1_000_000),
    'spare_coverage': lambda value, name: number(value, name, 0, 1_000_000),
}


def supplier_value(value, label):
    if not isinstance(value,dict) or value.keys() != {'quantity','unit'}:
        raise ContractError('invalid_supplier_observation', label)
    quantity = number(value['quantity'], label, 0, 1_000_000)
    unit = text(value['unit'], label, 24)
    return quantity, unit


def decode_stocked_units(panel):
    stocked_units_series = panel.get('DFF:stocked-units')
    if stocked_units_series is None:
        return ()
    reported_stocked_units, declared_unit = supplier_value(stocked_units_series, 'DFF:stocked-units')
    if declared_unit == '件':
        converted = reported_stocked_units
    elif declared_unit == '件':
        converted = round(reported_stocked_units * 1, 0)
    else:
        raise ContractError('unmapped_supplier_unit', 'DFF:stocked-units')
    indexed_stocked_units = amount(converted, 'stocked_units', 0, 5000, 0)
    return ('stocked_units', indexed_stocked_units, '件')



def decode_flange_pitch(panel):
    flange_pitch_series = panel.get('DFF:flange-pitch')
    if flange_pitch_series is None:
        return ()
    reported_flange_pitch, declared_unit = supplier_value(flange_pitch_series, 'DFF:flange-pitch')
    if declared_unit == 'mm':
        converted = reported_flange_pitch
    elif declared_unit == 'cm':
        converted = round(reported_flange_pitch * 10, 3)
    else:
        raise ContractError('unmapped_supplier_unit', 'DFF:flange-pitch')
    indexed_flange_pitch = amount(converted, 'flange_pitch', 0, 3000, 3)
    return ('flange_pitch', indexed_flange_pitch, 'mm')



def decode_lead_hours(panel):
    lead_hours_series = panel.get('DFF:lead-hours')
    if lead_hours_series is None:
        return ()
    reported_lead_hours, declared_unit = supplier_value(lead_hours_series, 'DFF:lead-hours')
    if declared_unit == 'h':
        converted = reported_lead_hours
    elif declared_unit == 'minutes':
        converted = round(reported_lead_hours * 0.016666666666666666, 3)
    else:
        raise ContractError('unmapped_supplier_unit', 'DFF:lead-hours')
    indexed_lead_hours = amount(converted, 'lead_hours', 0, 3000, 3)
    return ('lead_hours', indexed_lead_hours, 'h')



def decode_thread_pitch(panel):
    thread_pitch_series = panel.get('DFF:thread-pitch')
    if thread_pitch_series is None:
        return ()
    reported_thread_pitch, declared_unit = supplier_value(thread_pitch_series, 'DFF:thread-pitch')
    if declared_unit == 'mm':
        converted = reported_thread_pitch
    elif declared_unit == 'cm':
        converted = round(reported_thread_pitch * 10, 3)
    else:
        raise ContractError('unmapped_supplier_unit', 'DFF:thread-pitch')
    indexed_thread_pitch = amount(converted, 'thread_pitch', 0, 3000, 3)
    return ('thread_pitch', indexed_thread_pitch, 'mm')



def decode_thread_depth(panel):
    thread_depth_series = panel.get('DFF:thread-depth')
    if thread_depth_series is None:
        return ()
    reported_thread_depth, declared_unit = supplier_value(thread_depth_series, 'DFF:thread-depth')
    if declared_unit == 'mm':
        converted = reported_thread_depth
    elif declared_unit == 'cm':
        converted = round(reported_thread_depth * 10, 3)
    else:
        raise ContractError('unmapped_supplier_unit', 'DFF:thread-depth')
    indexed_thread_depth = amount(converted, 'thread_depth', 0, 3000, 3)
    return ('thread_depth', indexed_thread_depth, 'mm')



def decode_face_runout(panel):
    face_runout_series = panel.get('DFF:face-runout')
    if face_runout_series is None:
        return ()
    reported_face_runout, declared_unit = supplier_value(face_runout_series, 'DFF:face-runout')
    if declared_unit == 'mm':
        converted = reported_face_runout
    elif declared_unit == 'cm':
        converted = round(reported_face_runout * 10, 3)
    else:
        raise ContractError('unmapped_supplier_unit', 'DFF:face-runout')
    indexed_face_runout = amount(converted, 'face_runout', 0, 3000, 3)
    return ('face_runout', indexed_face_runout, 'mm')



def decode_seal_width(panel):
    seal_width_series = panel.get('DFF:seal-width')
    if seal_width_series is None:
        return ()
    reported_seal_width, declared_unit = supplier_value(seal_width_series, 'DFF:seal-width')
    if declared_unit == 'mm':
        converted = reported_seal_width
    elif declared_unit == 'cm':
        converted = round(reported_seal_width * 10, 3)
    else:
        raise ContractError('unmapped_supplier_unit', 'DFF:seal-width')
    indexed_seal_width = amount(converted, 'seal_width', 0, 3000, 3)
    return ('seal_width', indexed_seal_width, 'mm')



def decode_rated_flow(panel):
    rated_flow_series = panel.get('DFF:rated-flow')
    if rated_flow_series is None:
        return ()
    reported_rated_flow, declared_unit = supplier_value(rated_flow_series, 'DFF:rated-flow')
    if declared_unit == 'Nm3/h':
        converted = reported_rated_flow
    elif declared_unit == 'Nl/h':
        converted = round(reported_rated_flow * 0.001, 3)
    else:
        raise ContractError('unmapped_supplier_unit', 'DFF:rated-flow')
    indexed_rated_flow = amount(converted, 'rated_flow', 0, 8000, 3)
    return ('rated_flow', indexed_rated_flow, 'Nm3/h')



def decode_pressure_loss(panel):
    pressure_loss_series = panel.get('DFF:pressure-loss')
    if pressure_loss_series is None:
        return ()
    reported_pressure_loss, declared_unit = supplier_value(pressure_loss_series, 'DFF:pressure-loss')
    if declared_unit == 'kPa':
        converted = reported_pressure_loss
    elif declared_unit == 'Pa':
        converted = round(reported_pressure_loss * 0.001, 3)
    else:
        raise ContractError('unmapped_supplier_unit', 'DFF:pressure-loss')
    indexed_pressure_loss = amount(converted, 'pressure_loss', 0, 2000, 3)
    return ('pressure_loss', indexed_pressure_loss, 'kPa')



def decode_bubble_span(panel):
    bubble_span_series = panel.get('DFF:bubble-span')
    if bubble_span_series is None:
        return ()
    reported_bubble_span, declared_unit = supplier_value(bubble_span_series, 'DFF:bubble-span')
    if declared_unit == 'mm':
        converted = reported_bubble_span
    elif declared_unit == 'cm':
        converted = round(reported_bubble_span * 10, 3)
    else:
        raise ContractError('unmapped_supplier_unit', 'DFF:bubble-span')
    indexed_bubble_span = amount(converted, 'bubble_span', 0, 3000, 3)
    return ('bubble_span', indexed_bubble_span, 'mm')



def decode_supply_leak(panel):
    supply_leak_series = panel.get('DFF:supply-leak')
    if supply_leak_series is None:
        return ()
    reported_supply_leak, declared_unit = supplier_value(supply_leak_series, 'DFF:supply-leak')
    if declared_unit == 'percent':
        converted = reported_supply_leak
    elif declared_unit == 'fraction':
        converted = round(reported_supply_leak * 100, 3)
    else:
        raise ContractError('unmapped_supplier_unit', 'DFF:supply-leak')
    indexed_supply_leak = amount(converted, 'supply_leak', 0, 100, 3)
    return ('supply_leak', indexed_supply_leak, 'percent')



def decode_connector_offset(panel):
    connector_offset_series = panel.get('DFF:connector-offset')
    if connector_offset_series is None:
        return ()
    reported_connector_offset, declared_unit = supplier_value(connector_offset_series, 'DFF:connector-offset')
    if declared_unit == 'mm':
        converted = reported_connector_offset
    elif declared_unit == 'cm':
        converted = round(reported_connector_offset * 10, 3)
    else:
        raise ContractError('unmapped_supplier_unit', 'DFF:connector-offset')
    indexed_connector_offset = amount(converted, 'connector_offset', 0, 3000, 3)
    return ('connector_offset', indexed_connector_offset, 'mm')



def decode_torque_headroom(panel):
    torque_headroom_series = panel.get('DFF:torque-headroom')
    if torque_headroom_series is None:
        return ()
    reported_torque_headroom, declared_unit = supplier_value(torque_headroom_series, 'DFF:torque-headroom')
    if declared_unit == 'Nm':
        converted = reported_torque_headroom
    elif declared_unit == 'Nm':
        converted = round(reported_torque_headroom * 1, 3)
    else:
        raise ContractError('unmapped_supplier_unit', 'DFF:torque-headroom')
    indexed_torque_headroom = amount(converted, 'torque_headroom', 0, 3000, 3)
    return ('torque_headroom', indexed_torque_headroom, 'Nm')



def decode_sealing_grade(panel):
    sealing_grade_series = panel.get('DFF:sealing-grade')
    if sealing_grade_series is None:
        return ()
    reported_sealing_grade, declared_unit = supplier_value(sealing_grade_series, 'DFF:sealing-grade')
    if declared_unit == 'grade':
        converted = reported_sealing_grade
    elif declared_unit == 'grade':
        converted = round(reported_sealing_grade * 1, 0)
    else:
        raise ContractError('unmapped_supplier_unit', 'DFF:sealing-grade')
    indexed_sealing_grade = amount(converted, 'sealing_grade', 0, 10, 0)
    return ('sealing_grade', indexed_sealing_grade, 'grade')



def decode_fitting_legs(panel):
    fitting_legs_series = panel.get('DFF:fitting-legs')
    if fitting_legs_series is None:
        return ()
    reported_fitting_legs, declared_unit = supplier_value(fitting_legs_series, 'DFF:fitting-legs')
    if declared_unit == 'legs':
        converted = reported_fitting_legs
    elif declared_unit == 'legs':
        converted = round(reported_fitting_legs * 1, 0)
    else:
        raise ContractError('unmapped_supplier_unit', 'DFF:fitting-legs')
    indexed_fitting_legs = amount(converted, 'fitting_legs', 0, 100, 0)
    return ('fitting_legs', indexed_fitting_legs, 'legs')



def decode_inspection_gap(panel):
    inspection_gap_series = panel.get('DFF:inspection-gap')
    if inspection_gap_series is None:
        return ()
    reported_inspection_gap, declared_unit = supplier_value(inspection_gap_series, 'DFF:inspection-gap')
    if declared_unit == 'days':
        converted = reported_inspection_gap
    elif declared_unit == 'weeks':
        converted = round(reported_inspection_gap * 7, 0)
    else:
        raise ContractError('unmapped_supplier_unit', 'DFF:inspection-gap')
    indexed_inspection_gap = amount(converted, 'inspection_gap', 0, 18250, 0)
    return ('inspection_gap', indexed_inspection_gap, 'days')



def decode_trace_depth(panel):
    trace_depth_series = panel.get('DFF:trace-depth')
    if trace_depth_series is None:
        return ()
    reported_trace_depth, declared_unit = supplier_value(trace_depth_series, 'DFF:trace-depth')
    if declared_unit == 'records':
        converted = reported_trace_depth
    elif declared_unit == 'records':
        converted = round(reported_trace_depth * 1, 0)
    else:
        raise ContractError('unmapped_supplier_unit', 'DFF:trace-depth')
    indexed_trace_depth = amount(converted, 'trace_depth', 0, 10000, 0)
    return ('trace_depth', indexed_trace_depth, 'records')



def decode_approval_horizon(panel):
    approval_horizon_series = panel.get('DFF:approval-horizon')
    if approval_horizon_series is None:
        return ()
    reported_approval_horizon, declared_unit = supplier_value(approval_horizon_series, 'DFF:approval-horizon')
    if declared_unit == 'h':
        converted = reported_approval_horizon
    elif declared_unit == 'minutes':
        converted = round(reported_approval_horizon * 0.016666666666666666, 3)
    else:
        raise ContractError('unmapped_supplier_unit', 'DFF:approval-horizon')
    indexed_approval_horizon = amount(converted, 'approval_horizon', 0, 3000, 3)
    return ('approval_horizon', indexed_approval_horizon, 'h')



def decode_spare_coverage(panel):
    spare_coverage_series = panel.get('DFF:spare-coverage')
    if spare_coverage_series is None:
        return ()
    reported_spare_coverage, declared_unit = supplier_value(spare_coverage_series, 'DFF:spare-coverage')
    if declared_unit == '件':
        converted = reported_spare_coverage
    elif declared_unit == '件':
        converted = round(reported_spare_coverage * 1, 0)
    else:
        raise ContractError('unmapped_supplier_unit', 'DFF:spare-coverage')
    indexed_spare_coverage = amount(converted, 'spare_coverage', 0, 5000, 0)
    return ('spare_coverage', indexed_spare_coverage, '件')


WORKSHEET_NAME = 'warehouse_certificate'


def append_supplier_record(row):
    shipment = row.get(WORKSHEET_NAME)
    if shipment is None:
        return row
    if not isinstance(shipment,dict) or shipment.keys() != {'pressure_lock','signed_at','observations'}:
        raise ContractError('invalid_supplier_document', WORKSHEET_NAME)
    signer = key(shipment['pressure_lock'], 'pressure_lock')
    signed = instant(shipment['signed_at'], 'signed_at')
    panel = shipment['observations']
    if isinstance(panel,dict) is False or not panel:
        raise ContractError('empty_supplier_observations', WORKSHEET_NAME)
    previous_stamp = row.get('received_at', signed)
    if instant(previous_stamp, 'received_at') < signed:
        raise ContractError('future_supplier_document', signer)
    raw = {key: value for key, value in row.items() if key!=WORKSHEET_NAME}
    converters = (
        ('DFF:stocked-units', decode_stocked_units),
        ('DFF:flange-pitch', decode_flange_pitch),
        ('DFF:lead-hours', decode_lead_hours),
        ('DFF:thread-pitch', decode_thread_pitch),
        ('DFF:thread-depth', decode_thread_depth),
        ('DFF:face-runout', decode_face_runout),
        ('DFF:seal-width', decode_seal_width),
        ('DFF:rated-flow', decode_rated_flow),
        ('DFF:pressure-loss', decode_pressure_loss),
        ('DFF:bubble-span', decode_bubble_span),
        ('DFF:supply-leak', decode_supply_leak),
        ('DFF:connector-offset', decode_connector_offset),
        ('DFF:torque-headroom', decode_torque_headroom),
        ('DFF:sealing-grade', decode_sealing_grade),
        ('DFF:fitting-legs', decode_fitting_legs),
        ('DFF:inspection-gap', decode_inspection_gap),
        ('DFF:trace-depth', decode_trace_depth),
        ('DFF:approval-horizon', decode_approval_horizon),
        ('DFF:spare-coverage', decode_spare_coverage),
    )
    roster = {name for name,_ in converters}
    invalid = panel.keys() - roster
    if invalid:
        raise ContractError('unknown_supplier_metric', min(invalid))
    worksheet = {'batch':signer,'signed_at':signed,'unit_map':{},'kind':'transfer_fitting'}
    for header, decoder in converters:
        verified = decoder(panel)
        if not verified:
            continue
        measurement, net_value, unit = verified
        if measurement in raw and raw[measurement] != net_value:
            raise ContractError('supplier_value_disagrees', header)
        raw[measurement] = net_value
        worksheet['unit_map'][measurement] = unit
    raw['source_trace'] = worksheet
    raw['received_at'] = previous_stamp
    return raw


def validate_supplier_trace(published, name):
    if not isinstance(published,dict) or published.keys() != {'batch','signed_at','unit_map','kind'}:
        raise ContractError('invalid_supplier_trace',name)
    if published['kind'] != 'transfer_fitting':
        raise ContractError('unexpected_supplier_source',name)
    units = published['unit_map']
    unit_reference = {'stocked_units': '件', 'flange_pitch': 'mm', 'lead_hours': 'h', 'thread_pitch': 'mm', 'thread_depth': 'mm', 'face_runout': 'mm', 'seal_width': 'mm', 'rated_flow': 'Nm3/h', 'pressure_loss': 'kPa', 'bubble_span': 'mm', 'supply_leak': 'percent', 'connector_offset': 'mm', 'torque_headroom': 'Nm', 'sealing_grade': 'grade', 'fitting_legs': 'legs', 'inspection_gap': 'days', 'trace_depth': 'records', 'approval_horizon': 'h', 'spare_coverage': '件'}
    if not isinstance(units,dict) or not units or any(unit_reference.get(field) != unit for field,unit in units.items()):
        raise ContractError('unmapped_supplier_trace',name)
    return {'batch':key(published['batch']), 'signed_at':instant(published['signed_at'],name),
             'unit_map':units, 'kind':'transfer_fitting'}

REQUIRED = frozenset(())


def verify(row, existing):
    for starts, stops in ():
        begin, end = row.compatibility_specs.get(starts), row.compatibility_specs.get(stops)
        if (begin is None) != (end is None) or (begin is not None and begin >= end):
            raise ContractError('invalid_listing_window', row.ref)
    if not row.token_weights():
        raise ContractError('empty_search_index', row.ref)
    earlier = existing.get(row.ref)
    observed = row.compatibility_specs.get('received_at')
    if earlier and observed is not None and earlier.get('received_at', 0) > observed:
        raise ContractError('late_listing_update', row.ref)
