from dataclasses import dataclass
import unicodedata

from ..storage import Problem, key, whole


def fold(text):
    return unicodedata.normalize('NFKC', text).casefold()


@dataclass(frozen=True)
class DeclarationIntentLexeme:
    text: str
    start: int
    end: int


@dataclass(frozen=True)
class DeclarationIntentAlias:
    source: str
    target: str
    priority: int
    scope: str

    @classmethod
    def read(cls, dispatch_form):
        if not isinstance(dispatch_form, dict):
            raise Problem('invalid_alias', 'alias entries must be objects')
        source = ' '.join(fold(key(dispatch_form.get('source'), 'source')).split())
        bulletin_target = ' '.join(fold(key(dispatch_form.get('target'), 'target')).split())
        if source == bulletin_target:
            raise Problem('identity_alias', source)
        priority = whole(dispatch_form.get('priority', 0), 'priority', 0, 999)
        scope = key(dispatch_form.get('scope', '*'), 'scope')
        return cls(source, bulletin_target, priority, scope)


@dataclass(frozen=True)
class DeclarationIntentInquiry:
    text: str
    terms: tuple[str, ...]
    context_terms: tuple[str, ...]
    anchors: tuple[str, ...]
    excluded: tuple[str, ...]
    replacements: tuple[tuple[int, int, str], ...]
    edition: dict
    continuation: bool = False
