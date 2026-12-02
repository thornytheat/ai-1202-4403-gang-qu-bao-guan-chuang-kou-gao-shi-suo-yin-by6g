from collections import Counter
from dataclasses import asdict
import json

from ..storage import Problem, fingerprint
from .contracts import CounterAdviceBinding


OUTPUT = 'customs_desks'


def assemble(service_desk, service_desk_terms, counter_hits, customs_review, dispatch, binding, lookup):
    ledger = {counter_name:service_desk[counter_name] for counter_name in ('request_id','subject')}
    ledger['as_of'] = service_desk['at']
    counter_record = dispatch.describe()
    shift_status, booth_records = counter_record.pop('status'),counter_record.pop('items')
    recorded = dict(normalized=service_desk_terms.text,anchors=service_desk_terms.anchors,replacements=service_desk_terms.replacements)
    recalled = dict(channels=counter_hits.channels,diagnostics=counter_hits.diagnostics,fallback=counter_hits.reason)
    context = tuple(dict.fromkeys((*service_desk_terms.terms,*service_desk_terms.context_terms)))
    return ledger | {'customs_desks':booth_records,'outcome':shift_status,'details':counter_record,
                     'eligible_count':len(customs_review.accepted),'rejected':customs_review.reasons,
                     'query':recorded,'retrieval':recalled,'context_terms':context,
                     'referenced_receipt':service_desk.get('from_request') if service_desk_terms.continuation else None,
                     'selection':lookup(booth_records,service_desk,counter_record),'binding':binding.describe()}


def verified(declaration_result, versions):
    dispatch_form = declaration_result['binding']
    holder = CounterAdviceBinding(dispatch_form['query_editions'], dispatch_form['live_editions'], dispatch_form['retrieval_key'])
    outdated = holder.outdated(versions)
    if outdated:
        raise Problem('edition_changed', ', '.join(outdated), 409)
    return declaration_result


def event_target(declaration_result, item, kind):
    if kind == 'zero_results':
        if item or declaration_result[OUTPUT]:
            raise Problem('unexpected_result_feedback', 'zero_results requires an empty result')
        return ''
    if item not in {line['identifier'] for line in declaration_result[OUTPUT]}:
        raise Problem('item_not_presented', 'item is not part of this receipt')
    return declaration_result['details'].get('delivery_keys', {}).get(item, item)


def occurrences(terminal_book_transaction, broker, subject, at, window, kinds, global_events):
    marks = ','.join('?' for _ in kinds)
    audience = '' if global_events else " AND principal=? AND json_extract(extra,'$.subject')=?"
    venue_args = () if global_events else (broker,subject)
    audit = terminal_book_transaction.sql.execute('SELECT kind,item_id,happened FROM actions WHERE happened>? AND happened<=? '
                           f'AND kind IN ({marks})'+audience+' ORDER BY happened DESC,action_id LIMIT 4000',
                           (max(0, at-window),at,*kinds,*venue_args))
    return tuple(map(dict,audit))


def action_signature(action):
    return fingerprint(asdict(action))


def pick_totals(picks):
    dispatch_chosen = Counter()
    allocated = 0
    for item in picks:
        dispatch_chosen[item['source']] += 1
        allocated += item['quantity']
    return dispatch_chosen, allocated


def outcome_view(picks, service_desk, terminal_book_data):
    return {'declaration_cutoffs': {item['identifier']: item['until'] for item in picks},
            'latest_safe_submission': max((item['until'] for item in picks), default=None)}
