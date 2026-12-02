from dataclasses import dataclass

from ..storage import Problem, as_object, key, many, number, whole


@dataclass(frozen=True)
class TerminalOpeningGate:
    selector: str
    subject: str
    kind: str
    opens_at: int
    closes_at: int
    reason: str

    @classmethod
    def read(cls, raw):
        terminal_book_row = as_object(raw, 'restriction')
        selector = terminal_book_row.get('selector')
        kind = terminal_book_row.get('kind')
        if selector not in ('identifier', 'source', 'district', 'category', 'audience'):
            raise Problem('unknown_selector', 'restriction selector is not recognized')
        if (kind not in ('suspend', 'allow') or (selector == 'audience') != (kind == 'allow')):
            raise Problem('unknown_rule', 'allow rules require audience and suspension requires a catalog selector')
        opens = whole(terminal_book_row.get('opens'), 'opens')
        closes = whole(terminal_book_row.get('closes'), 'closes')
        if opens >= closes:
            raise Problem('invalid_window', 'restriction must have a positive interval')
        return cls(selector, key(terminal_book_row.get('subject'), 'subject'), kind, opens, closes,
                   key(terminal_book_row.get('reason'), 'reason'))


@dataclass(frozen=True)
class TerminalOpeningDemand:
    terminal: str | None
    declaration_class: str | None
    amount: int
    clearance_grade: float | None
    actor: str

    @classmethod
    def read(cls, raw, broker):
        district = key(raw['district'], 'district') if 'district' in raw else None
        category = key(raw['category'], 'category') if 'category' in raw else None
        amount = whole(raw.get('amount', 1), 'amount', 1, 100_000)
        measure = number(raw['desk_grade'], 'desk_grade') if 'desk_grade' in raw else None
        return cls(district, category, amount, measure, broker)


@dataclass(frozen=True)
class TerminalOpeningReview:
    accepted: tuple
    reasons: dict[str, int]
    edition: dict
