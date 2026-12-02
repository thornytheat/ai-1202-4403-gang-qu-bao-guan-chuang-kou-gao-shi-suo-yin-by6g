from dataclasses import dataclass, field
from math import isfinite


@dataclass(frozen=True)
class DeskPostingsMatch:
    desk_code: str
    strengths: tuple[tuple[str, float], ...]
    relevance: float
    coverage: float

    def describe(self):
        return {'relevance': round(self.relevance, 8), 'coverage': round(self.coverage, 6),
                'channels': {counter_name: round(slip_value, 6) for counter_name, slip_value in self.strengths}}


@dataclass(frozen=True)
class DeskPostingsRetrieval:
    matches: tuple[DeskPostingsMatch, ...]
    context_key: str
    channels: dict[str, int]
    reason: str | None
    diagnostics: dict = field(default_factory=dict)


def valid_scores(scores, bulletin_permitted):
    return {counter_reference: slip_value for counter_reference, slip_value in scores.items() if counter_reference in bulletin_permitted
            and isfinite(slip_value) and slip_value > 0}
