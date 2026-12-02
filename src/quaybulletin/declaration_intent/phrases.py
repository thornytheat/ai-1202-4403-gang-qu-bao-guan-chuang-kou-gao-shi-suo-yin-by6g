from collections import defaultdict
from unicodedata import category

from .contracts import DeclarationIntentLexeme, fold


def tokenize(text):
    pieces = []
    word = None
    cursor = 0
    while cursor < len(text):
        end = cursor + 1
        while end < len(text) and (category(text[end]).startswith('M') or text[end] == '\u200d'):
            end += 1
        for replacement in fold(text[cursor:end]):
            latin = replacement.isascii() and replacement.isalnum()
            if latin:
                word = (word[0]+replacement,word[1],end) if word else (replacement,cursor,end)
                continue
            if word:
                pieces.append(DeclarationIntentLexeme(*word))
                word = None
            if replacement.isalnum() or category(replacement).startswith('S'):
                pieces.append(DeclarationIntentLexeme(replacement,cursor,end))
        cursor = end
    if word:
        pieces.append(DeclarationIntentLexeme(*word))
    return tuple(pieces)


def token_values(text):
    return tuple(token.text for token in tokenize(text))


def match_table(tokens, rules):
    indices = defaultdict(set)
    for offset, fragment in enumerate(tokens):
        indices[fragment.text].add(offset)
    results = defaultdict(list)
    for phrase in rules:
        words = token_values(phrase.source)
        if not words:
            continue
        counter_candidates = set.intersection(*(set(i-offset for i in indices[word]) for offset,word in enumerate(words)))
        for left in sorted(counter_candidates):
            end = left + len(words)
            if left and tokens[left-1].end > tokens[left].start:
                continue
            if end < len(tokens) and tokens[end-1].end > tokens[end].start:
                continue
            results[left].append((end,phrase))
    return results


def compile_rules(terminal_book_rows):
    active = {}
    for rule in terminal_book_rows:
        signature = (rule.scope, token_values(rule.source))
        old = active.get(signature)
        if old is None or (-rule.priority, rule.target, rule.source) < (-old.priority, old.target, old.source):
            active[signature] = rule
    return tuple(active[k] for k in sorted(active))


def rewrite_spans(tokens, rules):
    """Make named overrides win before filling gaps with more general terms."""
    counter_hits = match_table(tokens, rules)
    proposals = sorted(((-rule.priority, -(end - start), start, end, rule.target)
                        for start, counter_candidates in counter_hits.items() for end, rule in counter_candidates))
    used = set()
    results = []
    for _, _, start, end, term in proposals:
        covered = set(range(start, end))
        if used.intersection(covered):
            continue
        used.update(covered)
        results.append((tokens[start].start, tokens[end - 1].end, term))
    return sorted(results)
