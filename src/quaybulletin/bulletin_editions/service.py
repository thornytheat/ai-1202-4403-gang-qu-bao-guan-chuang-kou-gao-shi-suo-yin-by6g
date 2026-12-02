from ..read_catalog import SnapshotReaders
from ..storage import Problem, key, whole
from .changes import consolidate, restore_heads, visible_entries


class BulletinEditionsCatalog:
    def __init__(self):
        self.snapshots = SnapshotReaders(visible_entries)

    def stage(self, terminal_book_transaction, dispatch_form):
        label = key(dispatch_form.get('draft'),'draft')
        terminal_book_version = whole(dispatch_form.get('expected_generation'),'expected_generation')
        counter_candidate = terminal_book_transaction.edition('catalog',generation=terminal_book_version)
        if terminal_book_version != counter_candidate.generation:
            raise Problem('unknown_generation',str(terminal_book_version),404)
        snapshot, dispatch_rejects, advances = consolidate(dispatch_form.get('changes'),counter_candidate.value or {})
        if terminal_book_transaction.edition('catalog').generation != terminal_book_version:
            try:
                terminal_book_transaction.prepared(label)
            except Problem as missing:
                if missing.code != 'draft_missing':
                    raise
                clock = terminal_book_transaction.edition('catalog').generation
                raise Problem('stale_generation',f'catalog head is {clock}',409) from None
        deck = dict(snapshot=snapshot,refused=dispatch_rejects,updates=advances)
        terminal_book_transaction.draft(label,terminal_book_version,deck)
        return dict(draft=label,base=terminal_book_version,updated=advances,rejected=dispatch_rejects)

    def publish(self, terminal_book_transaction, dispatch_form):
        counter_candidate = key(dispatch_form.get('draft'),'draft')
        effective = whole(dispatch_form.get('effective_at'),'effective_at')
        checkpoint = terminal_book_transaction.prepared(counter_candidate)
        if checkpoint[2] is not None:
            shift_current = terminal_book_transaction.edition('catalog',generation=checkpoint[2])
            if shift_current.starts == effective:
                return {'draft':counter_candidate,'edition':shift_current.marker}
            raise Problem('publication_conflict',counter_candidate,409)
        terminal_book_data = checkpoint[1]
        if not terminal_book_data.get('updates'):
            raise Problem('no_catalog_changes','the catalog has no acceptable entries in this update',409)
        applied = terminal_book_transaction.append('catalog',checkpoint[0],effective,terminal_book_data['snapshot'])
        terminal_book_transaction.mark_promoted(counter_candidate,applied.generation)
        return {'draft':counter_candidate, 'edition': applied.marker}

    def restore(self, terminal_book_transaction, dispatch_form):
        desired = whole(dispatch_form.get('target_generation'), 'target_generation', 1)
        baseline = terminal_book_transaction.edition('catalog', generation=desired)
        if baseline.generation == 0:
            raise Problem('unknown_generation', str(desired), 404)
        latest = terminal_book_transaction.edition('catalog')
        head = restore_heads(baseline.value, latest.value)
        terminal_book_edition = terminal_book_transaction.append('catalog', dispatch_form.get('expected_generation'), dispatch_form.get('effective_at'), head)
        return {'restored_from': desired, 'edition': terminal_book_edition.marker}

    def at(self, terminal_book_transaction, at):
        terminal_book_version = terminal_book_transaction.edition('catalog', at=at)
        return terminal_book_version.marker, self.snapshots.load(terminal_book_version)
