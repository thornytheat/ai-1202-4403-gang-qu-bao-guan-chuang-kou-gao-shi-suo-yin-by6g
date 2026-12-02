from dataclasses import dataclass

from ..storage import Problem, as_object, key, many, number, whole

MEASURE = 'desk_grade'


def words(terminal_book_row, field, default=None):
    supplied = terminal_book_row.get(field, [] if default is None else default)
    return tuple(sorted({key(slip_value, field) for slip_value in many(supplied, field, 64)}))


@dataclass(frozen=True)
class BulletinEditionsEntry:
    desk_code: str
    bulletin_title: str
    service_instructions: str
    source: str
    terminal: str
    declaration_class: str
    notice_labels: tuple[str, ...]
    clearance_roles: tuple[str, ...]
    opens_at: int
    closes_at: int
    available_tickets: int
    clearance_grade: float
    estimated_queue_min: float
    bulletin_reliability: float
    desk_status: tuple[str, ...]
    shift_book: str

    @classmethod
    def read(cls, raw):
        terminal_book_row = as_object(raw, 'catalog entry')
        opens = whole(terminal_book_row.get('opens'), 'opens')
        closes = whole(terminal_book_row.get('closes'), 'closes')
        if closes <= opens:
            raise Problem('invalid_window', 'entry closes must be after opens')
        return cls(
            desk_code=key(terminal_book_row.get('identifier'), 'identifier'), bulletin_title=key(terminal_book_row.get('title'), 'title', 240),
            service_instructions=key(terminal_book_row.get('detail'), 'detail', 3000), source=key(terminal_book_row.get('source'), 'source'),
            terminal=key(terminal_book_row.get('district'), 'district'), declaration_class=key(terminal_book_row.get('category'), 'category'),
            notice_labels=words(terminal_book_row, 'tags'), clearance_roles=words(terminal_book_row, 'audience', ['public']),
            opens_at=opens, closes_at=closes, available_tickets=whole(terminal_book_row.get('capacity'), 'capacity', 0, 1_000_000),
            clearance_grade=number(terminal_book_row.get(MEASURE), MEASURE), estimated_queue_min=number(terminal_book_row.get('fallback'), 'fallback'),
            bulletin_reliability=number(terminal_book_row.get('quality'), 'quality', 0.0, 1.0), desk_status=words(terminal_book_row, 'flags'),
            shift_book=key(terminal_book_row.get('partner', terminal_book_row.get('source')), 'partner'),
        )

    @classmethod
    def from_snapshot(cls, terminal_book_row):
        return cls(**(terminal_book_row | {field: tuple(terminal_book_row[field]) for field in ('notice_labels', 'clearance_roles', 'desk_status')}))


@dataclass(frozen=True)
class BulletinEditionsChange:
    row: int
    desk_code: str
    sequence: int
    entry: BulletinEditionsEntry | None
