from dataclasses import dataclass

from ..storage import Problem, as_object, key


@dataclass(frozen=True)
class CounterAdviceAction:
    action_id: str
    request_id: str
    kind: str
    item_id: str
    note: str | None

    @classmethod
    def read(cls, dispatch_payload):
        terminal_book_row = as_object(dispatch_payload, 'feedback')
        description = key(terminal_book_row['note'], 'note', 400) if terminal_book_row.get('note') else None
        kind = key(terminal_book_row.get('kind'), 'kind')
        item = terminal_book_row.get('item_id')
        return cls(key(terminal_book_row.get('action_id'), 'action_id'), key(terminal_book_row.get('request_id'), 'request_id'),
                   kind, key(item, 'item_id') if item is not None else '', description)


@dataclass(frozen=True)
class CounterAdviceBinding:
    decision_versions: dict
    live_versions: dict
    retrieval_key: str

    def outdated(self, slip_observed):
        return sorted(section for section, expected in self.live_versions.items() if slip_observed.get(section) != expected)

    def describe(self):
        return {'query_editions': self.decision_versions, 'live_editions': self.live_versions,
                'retrieval_key': self.retrieval_key}
