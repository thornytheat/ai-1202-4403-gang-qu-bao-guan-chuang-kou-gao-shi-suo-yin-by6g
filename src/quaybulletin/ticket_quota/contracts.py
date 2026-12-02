from dataclasses import dataclass

from ..storage import Problem, as_object, key, whole

LIVE_STATES = ('held', 'arrived')
RELEASE_STATES = ('withdrawn', 'timeout')


@dataclass(frozen=True)
class TicketHold:
    principal: str
    request_id: str
    desk_code: str
    quantity: int
    status: str
    held_at: int
    expires_at: int
    arrived_at: int | None
    released_at: int | None
    release_reason: str | None
    digest: str

    @classmethod
    def from_row(cls, row):
        return cls(row['principal'], row['request_id'], row['desk_code'], row['quantity'], row['status'],
                   row['held_at'], row['expires_at'], row['arrived_at'], row['released_at'],
                   row['release_reason'], row['digest'])

    @property
    def live(self):
        return self.status in LIVE_STATES

    def describe(self):
        return {'identifier': self.desk_code, 'quantity': self.quantity, 'status': self.status,
                'held_at': self.held_at, 'expires_at': self.expires_at, 'arrived_at': self.arrived_at,
                'released_at': self.released_at, 'release_reason': self.release_reason}


@dataclass(frozen=True)
class Ruling:
    decision: str
    basis: str
    detail: str

    @classmethod
    def read(cls, raw):
        payload = as_object(raw, 'ruling')
        decision = key(payload.get('decision'), 'decision')
        if decision not in ('retain', 'release'):
            raise Problem('unknown_ruling', "decision must be 'retain' or 'release'")
        basis = key(payload.get('basis'), 'basis', 240)
        detail = key(payload.get('detail'), 'detail', 420)
        return cls(decision, basis, detail)


@dataclass(frozen=True)
class ArrivalSlip:
    request_id: str
    desk_code: str
    quantity: int | None

    @classmethod
    def read(cls, raw):
        payload = as_object(raw, 'arrival')
        return cls(key(payload.get('request_id'), 'request_id'), key(payload.get('desk_code'), 'desk_code'),
                   whole(payload['quantity'], 'quantity', 1) if 'quantity' in payload else None)
