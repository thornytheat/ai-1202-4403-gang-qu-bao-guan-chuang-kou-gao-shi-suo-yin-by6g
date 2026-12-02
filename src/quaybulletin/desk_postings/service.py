from ..storage import fingerprint
from .contracts import DeskPostingsMatch, DeskPostingsRetrieval
from .matching import channel_counts, fractions, fused, hit_spans, inspect, lexical, prepared, secondary


class DeskPostingsFinder:
    def __init__(self, settings):
        self.settings = settings

    def search(self, service_desk_terms, counter_entries, versions):
        # The key describes the filtered index, not any hidden documents or other requests.
        cue = tuple(dict.fromkeys((*service_desk_terms.terms, *service_desk_terms.context_terms)))
        support = [counter.desk_code for counter in counter_entries]
        context = fingerprint({'query': cue, 'index_inputs': versions, 'eligible': sorted(support)})
        if not counter_entries:
            return DeskPostingsRetrieval((), context, {}, 'all_candidates_filtered')
        postings, lengths = prepared(tuple(counter_entries), fingerprint(versions))
        phrase = lexical(postings, lengths, cue)
        extra = secondary(service_desk_terms, counter_entries, cue)
        head = self.settings['per_channel']
        channels = {'terms': phrase, 'dispatch_tags': extra}
        if service_desk_terms.context_terms and not set(service_desk_terms.context_terms) <= set(service_desk_terms.terms):
            channels['prior_turn'] = lexical(postings, lengths, service_desk_terms.context_terms)
        return self.combine(channels, set(support), (postings,lengths), cue, context, head, service_desk_terms, counter_entries)

    def combine(self, channels, bulletin_permitted, index, cue, context, head, service_desk_terms, counter_entries):
        terminal_book_rows = fused(channels, bulletin_permitted, self.settings['rrf_floor'], head)
        portion = fractions(index[0], cue, terminal_book_rows)
        picks = []
        for counter_reference, values in terminal_book_rows.items():
            relevance = sum(values[channel] * self.settings['weights'].get(channel, 1.0) for channel in values)
            picks.append(DeskPostingsMatch(counter_reference, tuple(sorted(values.items())), relevance, portion.get(counter_reference, 0.0)))
        picks.sort(key=lambda item: (-item.relevance, -item.coverage, item.desk_code))
        dispatch_issued = tuple(picks[:self.settings['candidate_limit']])
        counts = channel_counts(terminal_book_rows, channels)
        return DeskPostingsRetrieval(dispatch_issued, context, counts, None if dispatch_issued else 'no_relevant_terms',
                         inspect(service_desk_terms,index,dispatch_issued,counter_entries) | {'title_matches':hit_spans(counter_entries,dispatch_issued,cue)})
