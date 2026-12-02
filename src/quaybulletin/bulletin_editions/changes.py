from collections import Counter, defaultdict
from dataclasses import asdict

from ..storage import Problem, as_object, key, many, whole
from .contracts import BulletinEditionsChange, BulletinEditionsEntry


def change_feed(terminal_book_rows):
    accepted = defaultdict(list)
    dispatch_rejects = []
    for line, raw in enumerate(many(terminal_book_rows, 'changes'), 1):
        try:
            terminal_book_row = as_object(raw, 'change')
            counter_reference = key(terminal_book_row.get('identifier'), 'identifier')
            operation = terminal_book_row.get('operation')
            sequence = whole(terminal_book_row.get('sequence'), 'sequence', 1)
            if operation not in ('upsert', 'withdraw'):
                raise Problem('bad_operation', 'use upsert or withdraw')
            counter = BulletinEditionsEntry.read(terminal_book_row) if operation == 'upsert' else None
            accepted[counter_reference].append(BulletinEditionsChange(line, counter_reference, sequence, counter))
        except Problem as error:
            dispatch_rejects.append({'row': line, 'reason': error.code})
    return accepted, dispatch_rejects


def consolidate(terminal_book_rows, terminal_book_previous):
    from heapq import heapify, heappop

    incoming, issues = change_feed(terminal_book_rows)
    declaration_result = terminal_book_previous.copy()
    signed = []
    for counter_ref in sorted(incoming):
        queue = [(-delta.sequence, delta.row, delta.entry) for delta in incoming[counter_ref]]
        heapify(queue)
        clock, origin, counter = heappop(queue)
        colliding = [(origin, counter)]
        while queue and clock == queue[0][0]:
            _, source, counter_candidate = heappop(queue)
            colliding.append((source, counter_candidate))
        unmatched = any(counter != counter_candidate for _, counter_candidate in colliding)
        if unmatched:
            for source, _ in colliding:
                issues.append({'row': source, 'reason': 'conflicting_change'})
            continue
        new_head = -clock
        earlier = terminal_book_previous.get(counter_ref)
        if earlier and new_head <= earlier['sequence']:
            stored_entry = earlier['entry']
            restored = BulletinEditionsEntry.from_snapshot(stored_entry) if stored_entry else None
            if restored != counter or new_head < earlier['sequence']:
                issues.append({'row': origin, 'reason': 'stale_row_sequence'})
            continue
        declaration_result[counter_ref] = {'sequence': new_head, 'entry': None if counter is None else asdict(counter)}
        signed.append(counter_ref)
    issues.sort(key=lambda review: review['row'])
    return declaration_result, issues, signed


def restore_heads(prior, latest):
    indexes = Counter({counter_ref: terminal_book_row['sequence'] for counter_ref, terminal_book_row in latest.items()})
    indexes |= Counter({counter_ref: terminal_book_row['sequence'] for counter_ref, terminal_book_row in prior.items()})
    return {counter_ref: dict(sequence=clock, entry=prior[counter_ref]['entry'] if counter_ref in prior else None)
            for counter_ref, clock in indexes.items()}


def visible_entries(terminal_book_version):
    source = terminal_book_version.value or {}
    return tuple(BulletinEditionsEntry.from_snapshot(item['entry']) for _, item in sorted(source.items()) if item['entry'] is not None)
