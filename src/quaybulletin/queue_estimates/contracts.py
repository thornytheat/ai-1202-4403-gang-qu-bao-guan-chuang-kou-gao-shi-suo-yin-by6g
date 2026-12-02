from dataclasses import dataclass

from ..storage import Problem, as_object, key, number, whole

LABEL = 'queue_minutes'
CURRENT = 'min'
LEGACY = 's'


@dataclass(frozen=True)
class QueueEstimatesObservation:
    desk_code: str
    sampled: int
    received: int
    schema: int
    unit: str
    value: float
    origin: str

    @classmethod
    def read(cls, raw):
        terminal_book_row = as_object(raw, 'observation')
        if terminal_book_row.get('field') != LABEL:
            raise Problem('unknown_feature', LABEL)
        sampled = whole(terminal_book_row.get('sampled'), 'sampled')
        received = whole(terminal_book_row.get('received'), 'received')
        if received < sampled:
            raise Problem('observation_clock_order', 'received before sampling')
        unit = key(terminal_book_row.get('unit'), 'unit')
        schema = whole(terminal_book_row.get('schema'), 'schema', 1, 100)
        slip_value = number(terminal_book_row.get('value'), 'value')
        return cls(key(terminal_book_row.get('identifier'), 'identifier'), sampled, received,
                   schema, unit, slip_value, key(terminal_book_row.get('origin'), 'origin'))

    @property
    def unique_key(self):
        return self.desk_code, self.sampled, self.received, self.schema, self.origin


@dataclass(frozen=True)
class QueueEstimatesFeature:
    value: float
    source: str
    age: int | None
    reason: str | None
    observations: tuple[tuple[str, int], ...] = ()

    def describe(self):
        return {'field': LABEL, 'value': self.value, 'unit': CURRENT, 'source': self.source,
                'age': self.age, 'reason': self.reason, 'observations': self.observations}
