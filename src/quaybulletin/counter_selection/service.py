from math import isfinite

from ..storage import Problem
from .contracts import CounterSelectionCandidate, CounterSelectionDecisionInput
from .selection import explain, plan


class CounterSelectionDeskDecision:
    def __init__(self, settings):
        self.settings = settings

    def choose(self, counter_entries, counter_hits, slip_signals, inquiry, service_desk_demand, service_desk, at, advisory_events, control=None, remaining_by_desk=None):
        by_identifier = {counter.desk_code: counter for counter in counter_entries}
        counter_candidates = []
        for match in counter_hits:
            item = by_identifier.get(match.desk_code)
            slip_feature = slip_signals.get(match.desk_code)
            if item is None or slip_feature is None:
                raise Problem('candidate_context_changed', 'inconsistent catalog, retrieval or feature input', 409)
            counter_candidates.append(CounterSelectionCandidate(item, match, slip_feature))
        environment = CounterSelectionDecisionInput(inquiry, service_desk_demand, at, service_desk['limit'], service_desk['subject'],
                                    service_desk['request_id'], tuple(advisory_events), control or {})
        dispatch_selection = plan(tuple(counter_candidates), environment, self.settings, remaining_by_desk)
        self.validate(dispatch_selection, by_identifier, environment, remaining_by_desk)
        dispatch_selection.details['allocation_notes'] = explain(dispatch_selection, counter_candidates, environment)
        return dispatch_selection

    def validate(self, plan_result, indexed, service_desk, remaining_by_desk=None):
        accepted = set()
        if len(plan_result.lines) > service_desk.limit:
            raise Problem('invalid_selection_count','exceeds publication window',409)
        seats = remaining_by_desk or {}
        total = 0
        for proposal in plan_result.lines:
            counter_ref = proposal.candidate.desk_code
            counter = indexed[counter_ref]
            if counter_ref in accepted:
                raise Problem('invalid_selection_count','duplicate proposal',409)
            seat_limit = seats.get(counter_ref, counter.available_tickets)
            if not isfinite(proposal.candidate.feature.value) or proposal.quantity not in range(1, seat_limit + 1):
                raise Problem('invalid_selection_quantity','proposal outside compatible capacity',409)
            total += proposal.quantity
            accepted.add(counter_ref)
        # A multi-ticket dossier is accepted only when the full ticket count is covered
        # by live remaining capacity; partial fills are reported, never silently passed.
        if total > service_desk.demand.amount:
            raise Problem('invalid_selection_quantity','over-allocation',409)
        if plan_result.status == 'counters_open' and total != service_desk.demand.amount:
            raise Problem('invalid_selection_quantity','under-allocation against requested tickets',409)
        self.verify_evidence(plan_result,indexed)

    def verify_evidence(self, plan_result, indexed):
        identifiers = [line.candidate.desk_code for line in plan_result.lines]
        if not self.settings['citations']:
            return
        source_ids = []
        for span in plan_result.details.get('citations', ()):
            counter_ref = span['identifier']
            counter = indexed.get(counter_ref)
            if counter is None or counter.service_instructions[span['start']:span['end']] != span['quote']:
                raise Problem('citation_changed', 'citation no longer maps to its exact source', 409)
            source_ids.append(counter_ref)
        if source_ids != identifiers:
            raise Problem('citation_missing', 'every answer must have the matching source span', 409)
