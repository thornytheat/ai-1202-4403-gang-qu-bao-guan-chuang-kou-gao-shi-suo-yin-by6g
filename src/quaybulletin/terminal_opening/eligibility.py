from collections import Counter, defaultdict

from ..declaration_intent.contracts import fold


def active_policy(gates, at, broker):
    suspended = defaultdict(list)
    audience = {'public'}
    for gate in gates:
        if not gate.opens_at <= at < gate.closes_at:
            continue
        if gate.kind == 'allow':
            broker_principal, role = gate.subject.split(':', 1)
            if broker_principal == broker:
                audience.add(role)
        else:
            suspended[(gate.selector, gate.subject)].append(gate.reason)
    return audience, suspended


def blocked(counter, policies):
    # Item-level documentation wins over location-wide restrictions in explanations.
    for counter_name in ('identifier', 'source', 'district', 'category'):
        counter_hits = policies.get((counter_name, getattr(counter, {'identifier': 'desk_code', 'district': 'terminal', 'category': 'declaration_class'}.get(counter_name, counter_name))))
        if counter_hits:
            return sorted(counter_hits)[0]
    return None


def prefilter(counter_entries, gates, service_desk_terms, service_desk_demand, at, settings):
    public, customs_constraints = active_policy(gates, at, service_desk_demand.actor)
    passed = []
    reasons = Counter()
    for counter in counter_entries:
        if not public.intersection(counter.clearance_roles):
            continue
        reason = blocked(counter, customs_constraints) or structural_reason(counter, service_desk_demand, service_desk_terms, at)
        reason = reason or domain_reason(counter, service_desk_demand, settings)
        if reason:
            reasons[reason] += 1
        else:
            passed.append(counter)
    return tuple(passed), dict(sorted(reasons.items()))


def structural_reason(counter, service_desk_demand, service_desk_terms, at):
    if not counter.opens_at <= at < counter.closes_at:
        return 'window_closed'
    if service_desk_demand.terminal and counter.terminal != service_desk_demand.terminal:
        return 'district_mismatch'
    if service_desk_demand.declaration_class and counter.declaration_class != service_desk_demand.declaration_class:
        return 'category_mismatch'
    if counter.available_tickets <= 0:
        return 'no_capacity'
    source = fold(' '.join((counter.desk_code, counter.bulletin_title, counter.service_instructions, *counter.notice_labels)))
    if service_desk_terms.anchors and not all(anchor in source for anchor in service_desk_terms.anchors):
        return 'wrong_model'
    if any(term in source for term in service_desk_terms.excluded):
        return 'excluded_phrase'
    return None


def domain_reason(counter, service_desk_demand, settings):
    if 'counter_not_opened' in counter.desk_status:
        return 'no_opening_signoff'
    if service_desk_demand.clearance_grade is not None and counter.clearance_grade < service_desk_demand.clearance_grade:
        return 'insufficient_declaration_level'
    # Remaining-ticket sufficiency is enforced against the live hard-hold ledger during
    # selection, not the static catalog capacity, so held seats are never re-dispatched.
    return None
