from collections import Counter
from dataclasses import replace
from itertools import groupby
from math import log1p

from .contracts import CounterSelectionDecision, CounterSelectionLine


def ordered(counter_candidates, penalty):
    return sorted(counter_candidates, key=lambda item: (*penalty(item), -item.match.relevance, item.desk_code))


def allocate(counter_candidates, limit, amount, reason, remaining_by_desk=None):
    """Place one multi-ticket dossier whole on the first desk with enough seats.

    A dossier is never split across desks: its handling time is accumulated over the
    full ticket count on the same window, so partial capacity cannot be cobbled together.
    ``remaining_by_desk`` maps desk codes to live remaining capacity after hard holds.
    """
    seats = remaining_by_desk or {}
    for counter_candidate in counter_candidates[:limit]:
        seat_limit = seats.get(counter_candidate.desk_code, counter_candidate.entry.available_tickets)
        if seat_limit >= amount:
            return (CounterSelectionLine(counter_candidate, amount, reason),), 0
    return (), amount


def placed(booth_records, limit, quantity, why):
    return tuple(CounterSelectionLine(item, quantity, why) for item in booth_records[:limit])


def diversify(booth_records, limit, per_group, attribute, penalty):
    remaining = list(booth_records)
    used = Counter()
    dispatch_issued = []
    while remaining and len(dispatch_issued) < limit:
        valid = [item for item in remaining if used[getattr(item.entry, attribute)] < per_group]
        if not valid:
            break
        choice = min(valid, key=lambda c: (*penalty(c, used[getattr(c.entry, attribute)]),
                                           -c.match.relevance, c.desk_code))
        used[getattr(choice.entry, attribute)] += 1
        remaining.remove(choice)
        dispatch_issued.append(choice)
    return dispatch_issued, dict(used)


def plan(counter_candidates, view, settings, remaining_by_desk=None):
    if not counter_candidates:
        return CounterSelectionDecision(reasons={'no_candidates': 1})
    return decide(counter_candidates, view, settings, remaining_by_desk)


def service_seconds_for(settings, quantity):
    # Multi-ticket dossiers accumulate handling time per ticket; a fixed single-ticket
    # duration would optimistically clear work that cannot finish before the cutoff.
    return settings['service_seconds'] * quantity


def projected_finish(item, at, settings, quantity=1):
    return at + round(item.feature.value * 60) + service_seconds_for(settings, quantity)


def decide(counter_candidates, view, settings, remaining_by_desk=None):
    seats = remaining_by_desk or {}
    requested = view.query_amount

    def capacity_of(item):
        return seats.get(item.desk_code, item.entry.available_tickets)

    # A desk qualifies only when it can take the whole dossier and finish it before the
    # closing cutoff on accumulated per-ticket handling time. No desk-level splitting.
    feasible = []
    reasons = Counter()
    for item in counter_candidates:
        if capacity_of(item) < requested:
            reasons['insufficient_tickets_remaining'] += 1
        elif projected_finish(item, view.at, settings, requested) >= item.entry.closes_at:
            reasons['cannot_finish_before_close'] += 1
        else:
            feasible.append(item)
    if not feasible:
        status = ('all_desks_close_before_completion'
                  if reasons.get('cannot_finish_before_close') and not reasons.get('insufficient_tickets_remaining')
                  else 'insufficient_tickets_remaining')
        return CounterSelectionDecision(status=status, reasons=dict(reasons) or {'no_capacity': len(counter_candidates)})

    ordered_desks = ordered(feasible, lambda item: (projected_finish(item, view.at, settings, requested),
                                                    -item.entry.clearance_grade))[:view.limit]
    lines, shortage = allocate(ordered_desks, view.limit, requested, 'can_complete_declaration', seats)
    if not lines:
        reasons['insufficient_tickets_remaining'] += requested
        return CounterSelectionDecision(status='insufficient_tickets_remaining', reasons=dict(reasons))
    details = {'projected_completion': {line.candidate.desk_code:
                                        projected_finish(line.candidate, view.at, settings, line.quantity)
                                        for line in lines},
               'service_seconds_per_ticket': settings['service_seconds'],
               'requested_tickets': requested, 'allocated_tickets': requested - shortage}
    if shortage > 0:
        reasons['insufficient_tickets_remaining'] += shortage
        return CounterSelectionDecision(lines, status='insufficient_tickets_remaining', reasons=dict(reasons), details=details)
    return CounterSelectionDecision(lines, status='counters_open', reasons=dict(reasons), details=details)


def explain(plan, counter_candidates, view):
    latest = plan.details.get('projected_completion',{})
    grace = {line.candidate.desk_code:line.candidate.entry.closes_at-latest[line.candidate.desk_code] for line in plan.lines}
    declined = sorted({counter.desk_code for counter in counter_candidates} - latest.keys())
    return {'remaining_after_service_seconds':grace,'unselected_review_desks':declined}
