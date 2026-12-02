from dataclasses import dataclass, field


@dataclass(frozen=True)
class CounterSelectionCandidate:
    entry: object
    match: object
    feature: object

    @property
    def desk_code(self):
        return self.entry.desk_code


@dataclass(frozen=True)
class CounterSelectionLine:
    candidate: CounterSelectionCandidate
    quantity: int
    reason: str

    def describe(self):
        counter_record = self.candidate.entry
        return {'identifier': counter_record.desk_code, 'title': counter_record.bulletin_title, 'source': counter_record.source,
                'district': counter_record.terminal, 'category': counter_record.declaration_class, 'quantity': self.quantity,
                'reason': self.reason, 'capacity': counter_record.available_tickets, 'desk_grade': counter_record.clearance_grade,
                'until': counter_record.closes_at, 'signals': self.candidate.feature.describe(),
                'retrieval': self.candidate.match.describe()}


@dataclass(frozen=True)
class CounterSelectionDecision:
    lines: tuple[CounterSelectionLine, ...] = ()
    status: str = 'no_match'
    reasons: dict = field(default_factory=dict)
    details: dict = field(default_factory=dict)

    def describe(self):
        return {'status': self.status, 'items': [line.describe() for line in self.lines],
                'reason_counts': self.reasons, **self.details}


@dataclass(frozen=True)
class CounterSelectionDecisionInput:
    query: object
    demand: object
    at: int
    limit: int
    subject: str
    as_of_receipt: str
    events: tuple[dict, ...]
    control: dict

    @property
    def query_amount(self):
        return self.demand.amount
