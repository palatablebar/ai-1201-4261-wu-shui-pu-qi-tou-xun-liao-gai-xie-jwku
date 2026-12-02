from heapq import heappop, heappush
import re

from ..schema import ContractError, active, number, phrase, terms, validate_request_filters

def resolve_glossary(rows, scope, at):
    applicable = [row for row in rows if active(row, at) and row.scope in ('global', scope)]
    applicable.sort(key=lambda row: (-(row.scope == scope), -row.priority, -row.starts, row.ref))
    references = {}
    for row in applicable:
        references.setdefault(row.form, row)
    return references


def resolve_terms(query, glossary, matches, expansion_limit=18):
    visited = set()
    queued = []
    for row in glossary.values():
        if matches(query, row.form):
            heappush(queued, (-len(row.form), -row.priority, row.ref, row.form, (row.form,)))
    expanded = []
    ancestry = []
    cycles = set()
    while queued and len(expanded) < expansion_limit:
        _, _, _, current, path = heappop(queued)
        if current in visited:
            continue
        visited.add(current)
        rule = glossary[current]
        ancestry.append(rule.ref)
        for target in rule.expansions:
            if target in path:
                cycles.add(target)
                continue
            if target not in expanded:
                expanded.append(target)
            if target in glossary and len(path) < 6:
                next_row = glossary[target]
                heappush(queued, (-len(target), -next_row.priority, next_row.ref, target, (*path, target)))
            if len(expanded) >= expansion_limit:
                break
    return expanded, ancestry, cycles


def bounded_phrase(query, form):
    return re.search(r'(?<!\w)' + re.escape(form) + r'(?!\w)', query) is not None


def rewrite(frame, rows):
    normalized = normalize(frame.demand)
    cleaned = normalized
    cleaned = strip_facets(frame, cleaned)
    dictionary = resolve_glossary(rows, frame.demand.scope, frame.demand.at)
    expansions, triggered, cycles = resolve_terms(cleaned, dictionary, matcher)
    clue_tokens = (token for form in (cleaned, *expansions) for token in terms(form))
    frame.flange_terms = tuple(dict.fromkeys(clue_tokens))[:40]
    frame.fit_trace['rewritten'] = cleaned
    frame.fit_trace['glossary_rules'] = triggered
    if cycles:
        frame.clearance_issues['alias_cycle_stopped'] += len(cycles)
    validate_required_airflow(frame)
    annotate(frame, normalized, expansions)


def normalize(demand):
    return re.sub(r'(?<=\d)\s*(?:nm3|nm³)\s*/\s*h', ' 风量', phrase(demand.query))


def matcher(query, form):
    return bounded_phrase(query, form)


def annotate(frame, cleaned, expansions):
    if triggered := frame.fit_trace.get('glossary_rules'):
        frame.fit_trace['expansion_count'] = len(expansions)


UNIT_TOKENS = {'件': ('件','units'), 'count': ('count','pcs'), 'h': ('h','小时'), 'mm': ('mm','毫米'),
               'Nm3/h': ('nm3/h','标方每小时'), 'kPa': ('kpa','千帕'), 'percent': ('%','％'),
               'Nm': ('nm','牛米'), 'grade': ('grade','级'), 'legs': ('legs','段'), 'days': ('d','天'),
               'records': ('records','条'), 'm': ('m','米'), 'deg': ('°','度'), 'Hz': ('hz','赫兹'),
               'parts': ('parts','份'), 'ratio': ('ratio','倍'), '册': ('册',), 'km': ('km','千米'),
               '张': ('张',), 'kW': ('kw','千瓦'), 'm/s': ('m/s','米每秒'), 'min': ('min','分钟'),
               'C': ('c','℃','摄氏度'), 'cm': ('cm','厘米'), 'kg': ('kg','千克'), 'kg/m3': ('kg/m3','千克每立方米'),
               '元': ('元',), '千元': ('千元',), '百人': ('百人',), '行': ('行',), '个': ('个',),
               '人': ('人',), '处': ('处',), 's': ('s','秒'), 'lph': ('l/h','升每小时'), 'years': ('y','年'),
               'months': ('months','月'), 'N': ('n','牛'), 'ms': ('ms','毫秒'), 'minutes': ('min','分钟'),
               'dB': ('db','分贝'), 'chars': ('chars','字符'), '晚': ('晚','夜')}


def decode_quantity(raw, unit):
    source = phrase(raw)
    accepted = sorted(UNIT_TOKENS[unit], key=len, reverse=True)
    for suffix in accepted:
        if source.endswith(suffix):
            source = source[:-len(suffix)].strip()
            break
    if not re.fullmatch(r'(?:[0-9]{1,7})(?:\.[0-9]{1,4})?', source):
        raise ContractError('invalid_query_measurement', raw)
    return number(float(source), unit, 0, 1_000_000)


MEASUREMENT_FIELDS = {
    'necessary_units': '件',
    'requested_pitch': 'mm',
    'latest_delivery_hours': 'h',
    'required_thread_pitch': 'mm',
    'minimum_thread_depth': 'mm',
    'maximum_face_runout': 'mm',
    'seal_clearance': 'mm',
    'required_flow': 'Nm3/h',
    'maximum_loss': 'kPa',
    'design_bubble_span': 'mm',
    'leakage_limit': 'percent',
    'offset_limit': 'mm',
    'mounting_torque': 'Nm',
    'requested_grade': 'grade',
    'allowed_legs': 'legs',
    'max_inspection_gap': 'days',
    'min_trace_depth': 'records',
    'install_delay': 'h',
    'minimum_spares': '件',
}


def strip_facets(frame, normalized):
    markers = re.compile(r'(?<!\w)([a-z][a-z0-9_]{2,63})\s*[=:]\s*([^ \t,;，；]+)')
    configured = {}
    parts = []
    previous = 0
    for marker in markers.finditer(normalized):
        name, raw = marker.group(1, 2)
        if name not in MEASUREMENT_FIELDS:
            continue
        if name in configured:
            raise ContractError('duplicate_query_measurement', name)
        configured[name] = decode_quantity(raw, MEASUREMENT_FIELDS[name])
        parts.append(normalized[previous:marker.start()])
        previous = marker.end()
    parts.append(normalized[previous:])
    for name, inferred in configured.items():
        if name in frame.demand.compatibility_specs and frame.demand.compatibility_specs[name] != inferred:
            raise ContractError('conflicting_query_measurement', name)
    if configured:
        from dataclasses import replace
        effective = validate_request_filters(configured | frame.demand.compatibility_specs)
        frame.demand = replace(frame.demand, compatibility_specs=effective)
        frame.fit_trace['quantities'] = configured
    return phrase(' '.join(parts))


def validate_required_airflow(frame):
    volume = frame.demand.compatibility_specs.get('airflow')
    if volume is None:
        return
    queried = frame.fit_trace.get('rewritten','')
    marks = set(re.findall(r'\b(?:dn[0-9]{2,4}|bspp|npt)\b',queried))
    if {'npt','bspp'}.issubset(marks):
        raise ContractError('conflicting_thread_specification','BSPP and NPT require separate quotations')
    previous = frame.demand.compatibility_specs.get('thread')
    forced = set([previous]) if isinstance(previous,str) else set(previous or ())
    known = marks & {'bspp','npt'}
    if forced and known and known.isdisjoint(forced):
        raise ContractError('conflicting_thread_specification','query and attachment disagree')
    frame.fit_trace['intent_marks'] = sorted(marks)
