from dataclasses import asdict
from itertools import groupby

from ..storage import Problem, many
from .contracts import TerminalOpeningGate, TerminalOpeningReview
from .eligibility import prefilter


def compiled_gates(terminal_book_rows):
    warnings = []
    parsed = []
    for position, terminal_book_row in enumerate(many(terminal_book_rows, 'rules'), 1):
        try:
            gate = TerminalOpeningGate.read(terminal_book_row)
            if gate.kind == 'allow':
                parts = gate.subject.split(':')
                if len(parts) != 2 or not all(parts) or parts[0] == 'reader':
                    raise Problem('invalid_grant', 'grant subject must be principal:role')
            parsed.append(gate)
        except Problem as error:
            warnings.append({'row': position, 'reason': error.code})
    from collections import defaultdict

    intervals = defaultdict(list)
    for clause in parsed:
        band = intervals[(clause.kind,clause.selector,clause.subject,clause.reason)]
        band.extend(((clause.opens_at, 1), (clause.closes_at, -1)))
    declaration_result = []
    for (kind,selector,subject,reason), advisory_events in sorted(intervals.items()):
        live = 0
        for epoch, increment in sorted(advisory_events, key=lambda pair:(pair[0],-pair[1])):
            if live == 0:
                begin = epoch
            live += increment
            if live == 0:
                declaration_result.append(TerminalOpeningGate(selector,subject,kind,begin,epoch,reason))
    return declaration_result, warnings



class TerminalOpeningRestrictions:
    def __init__(self, settings):
        self.settings = settings

    def update(self, terminal_book_transaction, dispatch_form):
        rules = dispatch_form.get('rules')
        parsed, dispatch_rejects = compiled_gates(rules)
        # An invalid replacement must never silently drop an active closure or ACL.
        if dispatch_rejects:
            raise Problem('invalid_restrictions', f'invalid policy rows: {dispatch_rejects}')
        terminal_book_edition = terminal_book_transaction.append('restrictions', dispatch_form.get('expected_generation'), dispatch_form.get('effective_at'),
                            [asdict(gate) for gate in parsed])
        return {'edition': terminal_book_edition.marker, 'rules': len(parsed), 'rejected': dispatch_rejects}

    def apply(self, terminal_book_transaction, counter_entries, service_desk_terms, service_desk_demand, at):
        terminal_book_edition = terminal_book_transaction.edition('restrictions', at=at)
        gates = tuple(TerminalOpeningGate(**rule) for rule in terminal_book_edition.value or ())
        dispatch_issued, dispatch_rejects = prefilter(counter_entries, gates, service_desk_terms, service_desk_demand, at, self.settings)
        return TerminalOpeningReview(dispatch_issued, dispatch_rejects, terminal_book_edition.marker)

    def covers(self, terminal_book_transaction, broker_principal, counter_entries, at):
        from .eligibility import active_policy, blocked

        stored = terminal_book_transaction.edition('restrictions', at=at)
        grants, suspended = active_policy(tuple(TerminalOpeningGate(**terminal_book_row) for terminal_book_row in stored.value or ()), at, broker_principal)
        return {counter.desk_code for counter in counter_entries if counter.opens_at <= at < counter.closes_at and
                grants.intersection(counter.clearance_roles) and not blocked(counter, suspended)}
