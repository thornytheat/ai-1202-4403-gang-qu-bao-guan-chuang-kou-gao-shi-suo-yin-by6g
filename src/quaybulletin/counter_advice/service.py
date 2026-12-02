import json

from ..storage import Problem, encoded, fingerprint
from .audit import action_signature, assemble, event_target, occurrences, outcome_view, verified
from .contracts import CounterAdviceAction


class CounterAdviceReceipts:
    def __init__(self, settings):
        self.settings = settings

    def request_key(self, service_desk):
        # An omitted time stays absent from the retry signature.
        return fingerprint(service_desk)

    def cached(self, terminal_book_transaction, broker, request_id, digest, editions):
        terminal_book_previous = terminal_book_transaction.receipt(broker, request_id)
        if terminal_book_previous is None:
            return None
        token, declaration_result = terminal_book_previous
        if digest != token:
            raise Problem('request_conflict', 'same request_id with different parameters', 409)
        return verified(declaration_result, editions)

    def retrieve(self, terminal_book_transaction, broker, request_id, editions):
        stored = terminal_book_transaction.receipt(broker, request_id)
        if stored is None:
            raise Problem('receipt_missing', 'no receipt for the current reader', 404)
        return verified(stored[1], editions)

    def write(self, terminal_book_transaction, broker, service_desk, digest, service_desk_terms, counter_hits, customs_review, dispatch, binding):
        declaration_result = assemble(service_desk, service_desk_terms, counter_hits, customs_review, dispatch, binding, outcome_view)
        terminal_book_transaction.save_receipt(broker, service_desk['request_id'], digest, declaration_result)
        return json.loads(encoded(declaration_result))

    def recheck(self, terminal_book_transaction, declaration_result, broker, now, terminal_book, customs_constraints):
        saved = {line['identifier'] for line in declaration_result['customs_desks']}
        if not saved:
            return declaration_result
        generation = declaration_result['binding']['query_editions']['catalog']['generation']
        published, current_entries = terminal_book.at(terminal_book_transaction, now)
        if generation != published['generation'] and not self.settings['citations']:
            current_entries = terminal_book.at(terminal_book_transaction, declaration_result['as_of'])[1]
        targets = tuple(counter for counter in current_entries if counter.desk_code in saved)
        bulletin_permitted = customs_constraints.covers(terminal_book_transaction, broker, targets, now)
        if saved != bulletin_permitted:
            raise Problem('eligibility_changed', 'cited or selected entries are no longer available', 409)
        return declaration_result

    def history(self, terminal_book_transaction, broker, subject, at):
        return occurrences(terminal_book_transaction, broker, subject, at, self.settings['event_horizon'], self.settings['actions'],
                           self.settings['shared_history'])

    def feedback(self, terminal_book_transaction, broker, raw, time, editions, recheck):
        action = CounterAdviceAction.read(raw)
        if self.settings['shared_history'] and broker not in self.settings['feedback_authorities']:
            raise Problem('feedback_authority_required', 'shared attendance requires staff', 403)
        if action.kind not in self.settings['actions']:
            raise Problem('unknown_feedback', action.kind)
        signature = action_signature(action)
        terminal_book_previous = terminal_book_transaction.action(broker, action.action_id)
        if terminal_book_previous is not None:
            if json.loads(terminal_book_previous['extra'])['signature'] != signature:
                raise Problem('action_conflict', action.action_id, 409)
            return {'action_id': action.action_id, 'recorded_at': terminal_book_previous['happened'], 'duplicate': True}
        answer = recheck(self.retrieve(terminal_book_transaction, broker, action.request_id, editions))
        if time < answer['as_of']:
            raise Problem('early_feedback', 'feedback cannot precede the decision')
        bulletin_target = event_target(answer, action.item_id, action.kind)
        routing = answer['details'].get('routing', {})
        terminal_book_transaction.save_action(broker, action.action_id, action.request_id, bulletin_target, action.kind, time,
                       {'signature': signature, 'subject': answer['subject'], 'note': action.note,
                        'variant': routing.get('variant'), 'experiment': routing.get('name')})
        return {'action_id': action.action_id, 'recorded_at': time, 'duplicate': False}
