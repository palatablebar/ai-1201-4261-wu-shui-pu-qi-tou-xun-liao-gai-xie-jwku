from dataclasses import dataclass
import time

from ..schema import ContractError, instant, integer, key, number, temporal


@dataclass(frozen=True, slots=True)
class TrialPolicy:
    ref: str
    starts: int
    ends: int | None
    review_at: int
    treatment_share: float
    min_receipts: int
    min_lift: float
    segment_drop: float
    fusion: dict

    @classmethod
    def parse(cls, data):
        unsupported = data.keys() - {'ref', 'starts', 'ends', 'review_at', 'treatment_share',
                                     'min_receipts', 'min_lift', 'segment_drop', 'fusion'}
        if unsupported:
            raise ContractError('unknown_trial_field', min(unsupported))
        starts, ends = temporal(data)
        review_at = instant(data.get('review_at'), 'review_at')
        if review_at <= starts:
            raise ContractError('invalid_review_window', 'review_at must be later than starts')
        if ends is not None and review_at > ends:
            raise ContractError('invalid_review_window', 'review_at must not exceed ends')
        return cls(
            key(data.get('ref'), 'ref'),
            starts,
            ends,
            review_at,
            number(data.get('treatment_share', 0.5), 'treatment_share', 0, 1),
            integer(data.get('min_receipts', 1), 'min_receipts', 0, 1_000_000),
            number(data.get('min_lift', 0.0), 'min_lift', -1, 1),
            number(data.get('segment_drop', 0.0), 'segment_drop', 0, 1),
            parse_fusion(data.get('fusion', {})),
        )

    def dump(self):
        return dict(ref=self.ref, starts=self.starts, ends=self.ends, review_at=self.review_at,
                    treatment_share=self.treatment_share, min_receipts=self.min_receipts,
                    min_lift=self.min_lift, segment_drop=self.segment_drop, fusion=self.fusion)


FUSION_FIELDS = {
    'lexical_weight': lambda value, name: number(value, name, 0, 10),
    'domain_weight': lambda value, name: number(value, name, 0, 10),
    'rrf_offset': lambda value, name: number(value, name, 1, 1000),
}


def parse_fusion(raw):
    if not isinstance(raw, dict):
        raise ContractError('invalid_fusion', 'fusion must be an object')
    unsupported = raw.keys() - FUSION_FIELDS.keys()
    if unsupported:
        raise ContractError('unknown_fusion_field', min(unsupported))
    return {name: FUSION_FIELDS[name](raw[name], name) for name in raw}


def verify(row, existing):
    for ref, prior in existing.items():
        prior_ends = prior['ends'] if prior['ends'] is not None else float('inf')
        row_ends = row.ends if row.ends is not None else float('inf')
        if row.starts < prior_ends and prior['starts'] < row_ends:
            raise ContractError('overlapping_trial_window', ref)


@dataclass(frozen=True, slots=True)
class InstallReceipt:
    receipt: str
    exposure: int
    ref: str
    at: int
    actor: str

    @classmethod
    def parse(cls, raw, actor=None):
        unknown = raw.keys() - {'receipt', 'exposure', 'ref', 'at', 'actor'}
        if unknown:
            raise ContractError('unknown_feedback_field', min(unknown))
        claimed = raw.get('actor', actor or 'operator')
        if actor is not None and claimed != actor:
            raise ContractError('actor_mismatch', 'the receipt actor is determined by the gateway')
        return cls(
            key(raw.get('receipt'), 'receipt'),
            integer(raw.get('exposure'), 'exposure', 1, 2**63 - 1),
            key(raw.get('ref'), 'ref'),
            instant(raw.get('at', int(time.time())), 'at'),
            key(claimed, 'actor'),
        )
