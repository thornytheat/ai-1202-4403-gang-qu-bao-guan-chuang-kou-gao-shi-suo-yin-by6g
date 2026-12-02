from dataclasses import replace
from time import time

from .storage import NoticeLedger, Problem, as_object, fingerprint, key, number, whole
from .declaration_intent.service import DeclarationIntentRewriter
from .bulletin_editions.service import BulletinEditionsCatalog
from .terminal_opening.contracts import TerminalOpeningDemand
from .terminal_opening.service import TerminalOpeningRestrictions
from .desk_postings.service import DeskPostingsFinder
from .queue_estimates.service import QueueEstimatesObservations, freshness, selection_counts
from .counter_selection.service import CounterSelectionDeskDecision
from .counter_advice.contracts import CounterAdviceBinding
from .counter_advice.service import CounterAdviceReceipts
from .ticket_quota.service import TicketQuotaLedger



class NoticeDesk:
    def __init__(self, path, settings, clock=None):
        self.clock = clock or (lambda: int(time()))
        self.settings = settings
        self.ledger = NoticeLedger(path)
        self.rewrite = DeclarationIntentRewriter()
        self.catalog = BulletinEditionsCatalog()
        self.policies = TerminalOpeningRestrictions(settings)
        self.finder = DeskPostingsFinder(settings)
        self.features = QueueEstimatesObservations(settings)
        self.decider = CounterSelectionDeskDecision(settings)
        self.receipts = CounterAdviceReceipts(settings)
        self.tickets = TicketQuotaLedger(settings)
        self.experiments = None
        self.commands = {'stage': self.catalog.stage, 'publish': self.catalog.publish, 'restore': self.catalog.restore,
                         'lexicon': self.rewrite.update, 'restrictions': self.policies.update,
                         'observations': self.features.append}
        self.streams = ['catalog', 'lexicon', 'restrictions', 'observations']
        if self.experiments is not None:
            self.streams.append('experiments')
            self.commands['experiment'] = self.experiments.update

    def manage(self, action, dispatch_form):
        customs_endpoint = self.commands.get(action)
        if customs_endpoint is None:
            raise Problem('operation_missing', action, 404)
        with self.ledger.transaction(writing=True) as terminal_book_transaction:
            return customs_endpoint(terminal_book_transaction, as_object(dispatch_form, 'administrative document'))

    def editions(self):
        with self.ledger.transaction() as terminal_book_transaction:
            now = self.clock()
            return {counter_name: {'active': terminal_book_transaction.edition(counter_name, at=now).marker, 'head': terminal_book_transaction.edition(counter_name).marker}
                    for counter_name in self.streams}

    def _live(self, terminal_book_transaction, now):
        live = {counter_name: terminal_book_transaction.edition(counter_name, at=now).marker for counter_name in self.streams}
        return live | {'settings': fingerprint(self.settings)}

    def _request(self, dispatch_form, now):
        terminal_book_data = as_object(dispatch_form, 'query')
        bulletin_permitted = {'text', 'scope', 'request_id', 'subject', 'at', 'amount', 'limit', 'district', 'category',
                   'desk_grade', 'from_request', 'experiment'}
        unknown = sorted(terminal_book_data.keys() - bulletin_permitted)
        if unknown:
            raise Problem('unrecognized_query_field', ', '.join(unknown))
        declaration_result = {counter_name: key(terminal_book_data[counter_name], counter_name) for counter_name in ('scope', 'district', 'category', 'from_request', 'experiment') if counter_name in terminal_book_data}
        declaration_result['request_id'] = key(terminal_book_data.get('request_id'), 'request_id')
        declaration_result['subject'] = key(terminal_book_data.get('subject', declaration_result['request_id']), 'subject')
        declaration_result['text'] = key(terminal_book_data.get('text'), 'text', 420)
        declaration_result['limit'] = whole(terminal_book_data.get('limit', 4), 'limit', 1, self.settings['display_limit'])
        declaration_result['amount'] = whole(terminal_book_data.get('amount', 1), 'amount', 1, self.settings['max_request'])
        if 'desk_grade' in terminal_book_data:
            declaration_result['desk_grade'] = number(terminal_book_data['desk_grade'], 'desk_grade')
        if 'at' in terminal_book_data:
            declaration_result['at'] = whole(terminal_book_data['at'], 'at', high=now)
        return declaration_result

    def search(self, dispatch_form, broker):
        broker = key(broker, 'actor')
        with self.ledger.transaction(writing=True) as terminal_book_transaction:
            now = self.clock()
            service_desk = self._request(dispatch_form, now)
            digest = self.receipts.request_key(service_desk)
            service_desk.setdefault('at', now)
            live = self._live(terminal_book_transaction, now)
            existing = self.receipts.cached(terminal_book_transaction, broker, service_desk['request_id'], digest, live)
            if existing is not None:
                return self.receipts.recheck(terminal_book_transaction, existing, broker, now, self.catalog, self.policies)
            return self.execute(terminal_book_transaction, broker, service_desk, now, live, digest)

    def candidates_at(self, terminal_book_transaction, service_desk_demand, as_of, now):
        terminal_book_version, counter_entries = self.catalog.at(terminal_book_transaction, as_of)
        if as_of != now:
            # Grant history is usable only when the principal still has access.
            permitted = self.policies.covers(terminal_book_transaction, service_desk_demand.actor, counter_entries, now)
            counter_entries = tuple(item for item in counter_entries if item.desk_code in permitted)
            if self.settings['citations']:
                shift_current = {item.desk_code: item for item in self.catalog.at(terminal_book_transaction, now)[1]}
                counter_entries = tuple(item for item in counter_entries if shift_current.get(item.desk_code) == item)
        return terminal_book_version, counter_entries

    def execute(self, journal, broker, form, received, live, fingerprint_):
        expected = form['at']
        # Timeout forfeitures return seats before capacity is read for a live dispatch.
        timed_out = self.tickets.sweep_timeouts(journal, received) if expected == received else ()
        parties = TerminalOpeningDemand.read(form,broker)
        past = ()
        source = form.get('from_request')
        if source:
            prior = self.receipts.retrieve(journal,broker,source,live)
            self.receipts.recheck(journal,prior,broker,received,self.catalog,self.policies)
            if expected < prior['as_of'] or prior['subject'] != form['subject']:
                raise Problem('invalid_conversation','prior result is outside the current question',409)
            past = prior['context_terms']
        terminal_book, booth_records = self.candidates_at(journal,parties,expected,received)
        parameters = self.rewrite.prepare(journal,form,expected,past)
        accepted = self.policies.apply(journal,booth_records,parameters,parties,expected)
        paths = {'catalog':terminal_book,'restrictions':accepted.edition,'lexicon':parameters.edition}
        discovered = self.finder.search(parameters,accepted.accepted,paths)
        index = {element.desk_code:element for element in accepted.accepted}
        possible = tuple(index[hit.desk_code] for hit in discovered.matches)
        epoch, slip_features = self.features.at(journal,possible,expected)
        versions = paths | {'observations':epoch}
        remaining_by_desk = ({entry.desk_code: self.tickets.remaining(journal, entry, received)
                              for entry in possible} if expected == received else None)
        report = self.decide_live(journal, parties, form, live, versions, received, parameters, discovered,
                                  possible, slip_features, remaining_by_desk)
        if report.status in ('all_desks_close_before_completion', 'insufficient_tickets_remaining'):
            # Never optimistically release a dossier that cannot be fully seated and
            # finished before closing; no hold is created and no ticket is deducted.
            code = 'all_desks_close_before_completion' if report.status == 'all_desks_close_before_completion' \
                else 'insufficient_tickets_remaining'
            raise Problem(code, report.status, 422)
        # A live dispatch hard-locks the seats; the same request_id retry is served from
        # the cached receipt above and can never deduct a second time.
        holds = self.tickets.reserve(journal, broker, form['request_id'], report.lines, expected, received, fingerprint_)
        if holds:
            report.details['ticket_holds'] = [hold.describe() for hold in holds]
            report.details['remaining_tickets'] = {
                entry.desk_code: self.tickets.remaining(journal, entry, received) for entry in possible}
        if timed_out:
            report.details['timeout_releases'] = [hold.describe() for hold in timed_out]
        chain = CounterAdviceBinding(versions,live,discovered.context_key)
        return self.receipts.write(journal,broker,form,fingerprint_,parameters,discovered,accepted,report,chain)

    def decide_live(self, terminal_book_transaction, service_desk_demand, service_desk, live, revisions, now, words, recall, counter_entries, values, remaining_by_desk=None):
        when = service_desk['at']
        advisory_events = self.receipts.history(terminal_book_transaction, service_desk_demand.actor, service_desk['subject'], when)
        trial = self.experiments
        control = trial.assignment(terminal_book_transaction, service_desk, service_desk_demand, when, now) if trial else None
        picked = self.decider.choose(counter_entries,recall.matches,values,words,service_desk_demand,service_desk,when,advisory_events,control,remaining_by_desk)
        if trial and picked.lines:
            revisions['experiments'] = live['experiments']
            trial.log_display(terminal_book_transaction,control,picked.details['routing'],now)
        picked.details['signal_summary'] = selection_counts(values)
        picked.details['signal_freshness'] = freshness(values,self.settings['feature_ttl'])
        return picked

    def receipt(self, broker, request_id):
        with self.ledger.transaction() as terminal_book_transaction:
            now = self.clock()
            declaration_result = self.receipts.retrieve(terminal_book_transaction, broker, key(request_id, 'request_id'), self._live(terminal_book_transaction, now))
            return self.receipts.recheck(terminal_book_transaction, declaration_result, broker, now, self.catalog, self.policies)

    def feedback(self, broker, dispatch_form):
        with self.ledger.transaction(writing=True) as terminal_book_transaction:
            now = self.clock()
            return self.receipts.feedback(terminal_book_transaction, broker, dispatch_form, now, self._live(terminal_book_transaction, now),
                                          lambda declaration_result: self.receipts.recheck(terminal_book_transaction, declaration_result, broker, now, self.catalog, self.policies))

    def _catalog_entry(self, journal, desk_code, now):
        _, entries = self.catalog.at(journal, now)
        for entry in entries:
            if entry.desk_code == desk_code:
                return entry
        raise Problem('unknown_desk', desk_code, 404)

    def _annotate_remaining(self, journal, receipt, now):
        if 'identifier' in receipt:
            entry = self._catalog_entry(journal, receipt['identifier'], now)
            receipt['remaining'] = self.tickets.remaining(journal, entry, now)
        return receipt

    def ticket_arrival(self, broker, dispatch_form):
        broker = key(broker, 'actor')
        with self.ledger.transaction(writing=True) as journal:
            now = self.clock()
            self.tickets.sweep_timeouts(journal, now)
            receipt = self.tickets.arrive(journal, broker, dispatch_form, now)
            return self._annotate_remaining(journal, receipt, now)

    def ticket_withdrawal(self, broker, dispatch_form):
        broker = key(broker, 'actor')
        with self.ledger.transaction(writing=True) as journal:
            now = self.clock()
            receipt = self.tickets.withdraw(journal, broker, dispatch_form, now)
            return self._annotate_remaining(journal, receipt, now)

    def ticket_ruling(self, broker, dispatch_form):
        broker = key(broker, 'actor')
        with self.ledger.transaction(writing=True) as journal:
            now = self.clock()
            receipt = self.tickets.rule(journal, broker, dispatch_form, now)
            return self._annotate_remaining(journal, receipt, now)

    def ticket_holds(self, broker, request_id):
        broker = key(broker, 'actor')
        with self.ledger.transaction(writing=True) as journal:
            now = self.clock()
            self.tickets.sweep_timeouts(journal, now)
            holds = self.tickets.holds_view(journal, broker, key(request_id, 'request_id'))
            view = [hold.describe() for hold in holds]
            for item in view:
                entry = self._catalog_entry(journal, item['identifier'], now)
                item['remaining'] = self.tickets.remaining(journal, entry, now)
                # Surface the cutoff so the bulletin entry can rule on on-site conditions.
                item['closes_at'] = entry.closes_at
            return {'request_id': request_id, 'holds': view, 'read_at': now}
