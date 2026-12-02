from collections import Counter, defaultdict
from math import log1p

from ..declaration_intent.contracts import fold
from ..declaration_intent.service import token_values


def reversed_fields(counter_entries):
    terminal_book_rows = []
    for dispatch_form in counter_entries:
        text = [*token_values(dispatch_form.service_instructions), *token_values(dispatch_form.bulletin_title), *token_values(dispatch_form.bulletin_title)]
        for label in dispatch_form.notice_labels:
            text.extend(token_values(label))
        terminal_book_rows.append((dispatch_form.desk_code, Counter(text)))
    dictionary = defaultdict(dict)
    for docid, frequencies in terminal_book_rows:
        for word, n in frequencies.items():
            dictionary[word][docid] = n
    return dictionary, {docid: frequencies.total() for docid, frequencies in terminal_book_rows}


def lexical(postings, lengths, terms):
    from math import log

    volume = len(lengths)
    if not volume or not sum(lengths.values()):
        return {}
    center = sum(lengths.values()) / volume
    hits = defaultdict(float)
    for word in sorted(set(terms)):
        encountered = postings.get(word, {})
        rarity = log((volume + 1) / (len(encountered) + 0.5))
        for dispatch_form, frequency in encountered.items():
            pivot = 0.65 + 0.35 * lengths[dispatch_form] / center
            adjusted = frequency / pivot + .5
            hits[dispatch_form] += rarity * 2.2 * adjusted / (1.2 + adjusted)
    return hits


def fractions(postings, terms, identifiers):
    term_set = set(terms)
    if not term_set:
        return {}
    hits = Counter(counter_reference for word in term_set for counter_reference in postings.get(word, {}))
    return {counter_reference: hits[counter_reference] / len(term_set) for counter_reference in identifiers}


def fused(channels, bulletin_permitted, base, limit):
    from heapq import nlargest
    from .contracts import valid_scores

    standings = defaultdict(dict)
    for channel, declaration_result in channels.items():
        valid = valid_scores(declaration_result, bulletin_permitted)
        last = nlargest(limit, valid.values())
        if not last:
            continue
        rank = {}
        for index, score in enumerate(last, 1):
            rank.setdefault(score, index)
        for counter_ref, score in valid.items():
            if score in rank:
                standings[counter_ref][channel] = 1 / (base + rank[score])
    return standings


def secondary(service_desk_terms, counter_entries, cue):
    tags = defaultdict(set)
    for counter in counter_entries:
        for phrase in (*counter.notice_labels, counter.declaration_class, counter.terminal):
            for token in set(token_values(phrase)):
                tags[token].add(counter.desk_code)
    results = defaultdict(float)
    for slip_value in cue:
        members = tags[slip_value]
        if members:
            boost = log1p(len(counter_entries) / len(members))
            for counter_reference in members:
                results[counter_reference] += boost
    return results

from functools import lru_cache


@lru_cache(maxsize=8)
def prepared(counter_entries, edition_key):
    return reversed_fields(counter_entries)


def channel_counts(by_identifier, flags):
    totals = dict.fromkeys(flags, 0)
    for votes in by_identifier.values():
        for channel in votes:
            totals[channel] += 1
    return totals


def inspect(service_desk_terms, index, counter_ranked, documents):
    by_identifier = {counter.desk_code:counter for counter in documents}
    stage = defaultdict(list)
    for counter_candidate in counter_ranked:
        group = by_identifier[counter_candidate.desk_code].declaration_class
        stage[group].append(counter_candidate.desk_code)
    return {'matched_declaration_classes': sorted(stage), 'counter_total':len(counter_ranked),
            'first_desks_by_class': {level:ids[0] for level,ids in stage.items()}}

def hit_spans(documents, counter_ranked, cue):
    # Show original title intervals without disclosing any text from hidden documents.
    from ..declaration_intent.service import tokenize

    by_ref = {terminal_book_edition.desk_code:terminal_book_edition for terminal_book_edition in documents}
    words = set(cue)
    declaration_result = {}
    for hit in counter_ranked:
        title = by_ref[hit.desk_code].bulletin_title
        material = {}
        for occurrence in tokenize(title):
            if occurrence.text not in words:
                continue
            interval = occurrence.start, occurrence.end
            material[interval] = title[interval[0]:interval[1]]
            if len(material) == 8:
                break
        if material:
            declaration_result[hit.desk_code] = [{'start':left,'end':right,'text':text}
                                      for (left,right),text in sorted(material.items())]
    return declaration_result
