from collections import Counter
from dataclasses import replace
from itertools import groupby
from math import log1p

from .contracts import CounterSelectionDecision, CounterSelectionLine


def ordered(counter_candidates, penalty):
    return sorted(counter_candidates, key=lambda item: (*penalty(item), -item.match.relevance, item.desk_code))


def allocate(counter_candidates, limit, amount, reason):
    remaining = amount
    accepted = []
    for counter_candidate in counter_candidates:
        allocated = min(remaining, counter_candidate.entry.available_tickets)
        if allocated > 0:
            accepted.append(CounterSelectionLine(counter_candidate, allocated, reason))
            remaining -= allocated
        if remaining == 0 or len(accepted) == limit:
            break
    return tuple(accepted), remaining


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


def plan(counter_candidates, view, settings):
    if not counter_candidates:
        return CounterSelectionDecision(reasons={'no_candidates': 1})
    return decide(counter_candidates, view, settings)


def decide(counter_candidates, view, settings):
    def projected_finish(item):
        return view.at + round(item.feature.value * 60) + settings['service_seconds']

    feasible = [item for item in counter_candidates if projected_finish(item) < item.entry.closes_at]
    slots = ordered(feasible, lambda item: (projected_finish(item), -item.entry.clearance_grade))[:view.limit]
    if not slots:
        return CounterSelectionDecision(status='all_desks_close_before_completion', reasons={'cannot_finish_before_close': len(counter_candidates)})
    return CounterSelectionDecision(placed(slots, view.limit, 1, 'can_complete_declaration'), 'counters_open',
                    reasons={'cannot_finish_before_close': len(counter_candidates) - len(feasible)},
                    details={'projected_completion': {item.desk_code: projected_finish(item) for item in slots}})


def explain(plan, counter_candidates, view):
    latest = plan.details.get('projected_completion',{})
    grace = {line.candidate.desk_code:line.candidate.entry.closes_at-latest[line.candidate.desk_code] for line in plan.lines}
    declined = sorted({counter.desk_code for counter in counter_candidates} - latest.keys())
    return {'remaining_after_service_seconds':grace,'unselected_review_desks':declined}
