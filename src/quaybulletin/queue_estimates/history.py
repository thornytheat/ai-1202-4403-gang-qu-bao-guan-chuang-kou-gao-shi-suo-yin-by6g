from collections import Counter, defaultdict
from dataclasses import asdict

from ..storage import Problem, many
from .contracts import CURRENT, LEGACY, QueueEstimatesFeature, QueueEstimatesObservation


def reconcile(existing, supplied):
    from ..storage import fingerprint

    applied = {QueueEstimatesObservation(**terminal_book_row).unique_key: terminal_book_row for terminal_book_row in existing}
    fingerprints = defaultdict(dict)
    payloads = {}
    problems = []
    for line_no, source in enumerate(many(supplied, 'rows'), 1):
        try:
            slip_datum = QueueEstimatesObservation.read(source)
        except Problem as error:
            problems.append({'row':line_no,'reason':error.code})
        else:
            item = asdict(slip_datum)
            checksum = fingerprint(item)
            counter_ref = slip_datum.unique_key
            fingerprints[counter_ref][line_no] = checksum
            payloads[(counter_ref, checksum)] = item
    for counter_ref, lines in fingerprints.items():
        hashes = set(lines.values())
        if counter_ref in applied:
            hashes.add(fingerprint(applied[counter_ref]))
        if len(hashes) == 1:
            applied[counter_ref] = payloads[(counter_ref, next(iter(hashes)))]
        else:
            problems.extend({'row':line_no,'reason':'conflicting_observation'} for line_no in lines)
    return [applied[identity] for identity in sorted(applied)], sorted(problems, key=lambda issue: issue['row'])


def normalized(terminal_book_row, settings):
    if terminal_book_row.schema == 2 and terminal_book_row.unit == CURRENT:
        slip_value = terminal_book_row.value
    elif terminal_book_row.schema == 1 and terminal_book_row.unit == LEGACY:
        slip_value = terminal_book_row.value * settings['legacy_factor']
    else:
        return None
    if not 0 <= slip_value <= settings['signal_max']:
        return None
    return round(slip_value, 8)


def select(terminal_book_history, at, slip_baseline, settings):
    from bisect import bisect_right

    timeline = sorted(terminal_book_history, key=lambda obs: obs.received)
    until = bisect_right(timeline, at, key=lambda obs: obs.received)
    index = timeline[:until]
    if not index:
        return QueueEstimatesFeature(slip_baseline, 'baseline', None, 'no_observation_as_of')
    horizon = at - settings['feature_ttl']
    usable = [item for item in index if horizon < item.sampled <= at]
    if not usable:
        return QueueEstimatesFeature(slip_baseline, 'baseline', None, 'expired_observation')
    converted = {item: normalized(item, settings) for item in usable}
    options = [(item, slip_value) for item, slip_value in converted.items() if slip_value is not None]
    if not options:
        return QueueEstimatesFeature(slip_baseline, 'baseline', None, 'incompatible_schema')
    return live_feature(options, at, settings)


def live_feature(usable, at, settings):
    from statistics import median

    latest = max(terminal_book_row.sampled for terminal_book_row, _ in usable)
    votes = {}
    for terminal_book_row, slip_value in usable:
        if terminal_book_row.sampled // 60 != latest // 60:
            continue
        terminal_book_previous = votes.get(terminal_book_row.origin)
        if terminal_book_previous is None or (terminal_book_row.sampled, terminal_book_row.schema, terminal_book_row.received) > (
                terminal_book_previous[0].sampled, terminal_book_previous[0].schema, terminal_book_previous[0].received):
            votes[terminal_book_row.origin] = (terminal_book_row, slip_value)
    amount = round(median(slip_value for _, slip_value in votes.values()), 8)
    return QueueEstimatesFeature(amount, 'median', at - latest, None,
                   tuple(sorted((terminal_book_row.origin, terminal_book_row.sampled) for terminal_book_row, _ in votes.values())))


def partition_observations(terminal_book_version, requested):
    """Bridge one edition to the current possible items and drop all unrelated histories."""
    counter_candidates = {counter.desk_code: [] for counter in requested}
    for snapshot in terminal_book_version.value or ():
        counter_ref = snapshot['desk_code']
        if counter_ref in counter_candidates:
            counter_candidates[counter_ref].append(QueueEstimatesObservation(**snapshot))
    return counter_candidates


def selection_counts(slip_signals):
    active = {key: slip_feature for key, slip_feature in slip_signals.items() if slip_feature.reason is None}
    unavailable = [key for key in sorted(slip_signals) if key not in active]
    report = {'headcount_estimate': unavailable}
    report['desk_queue_minutes'] = {counter_ref: item.value for counter_ref, item in sorted(active.items())}
    expected = sum(item.value for item in slip_signals.values())
    capacity = len(slip_signals)
    report['mean_counter_delay_min'] = round(expected / capacity,3) if capacity else None
    report['estimates_over_quarter_hour'] = [counter_ref for counter_ref,snapshot in sorted(slip_signals.items()) if snapshot.value>=15]
    valid_clock = [measure.age for measure in active.values() if measure.age is not None]
    report['oldest_timed_queue_s'] = max(valid_clock,default=None)
    return report


def freshness(slip_signals, horizon):
    updated = []
    near_expiry = []
    unsampled = []
    for reference, measurement in sorted(slip_signals.items()):
        if measurement.age is None:
            unsampled.append(reference)
            continue
        if measurement.age * 2 >= horizon:
            near_expiry.append(reference)
        else:
            updated.append(reference)
    return {'within_half_ttl': updated, 'older_readings': near_expiry, 'baseline_only': unsampled}
