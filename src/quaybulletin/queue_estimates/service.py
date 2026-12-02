from .history import freshness, partition_observations, reconcile, select, selection_counts


class QueueEstimatesObservations:
    def __init__(self, settings):
        self.settings = settings

    def append(self, terminal_book_transaction, dispatch_form):
        latest = terminal_book_transaction.edition('observations')
        terminal_book_rows, dispatch_rejects = reconcile(latest.value or (), dispatch_form.get('rows'))
        actual = terminal_book_transaction.append('observations', dispatch_form.get('expected_generation'), dispatch_form.get('effective_at'), terminal_book_rows)
        return {'edition': actual.marker, 'stored': len(terminal_book_rows), 'rejected': dispatch_rejects}

    def at(self, terminal_book_transaction, counter_entries, as_of):
        terminal_book_version = terminal_book_transaction.edition('observations',at=as_of)
        terminal_book_history = partition_observations(terminal_book_version,counter_entries)
        present = {}
        for bulletin_target in counter_entries:
            counter_reference = bulletin_target.desk_code
            present[counter_reference] = select(terminal_book_history[counter_reference],as_of,bulletin_target.estimated_queue_min,self.settings)
        return terminal_book_version.marker,present
