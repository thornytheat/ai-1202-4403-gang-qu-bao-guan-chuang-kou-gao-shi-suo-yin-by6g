from dataclasses import replace
import unittest

from quaybulletin.fixtures import load_scenario, load_settings
from quaybulletin.bulletin_editions.contracts import BulletinEditionsEntry
from quaybulletin.terminal_opening.contracts import TerminalOpeningDemand
from quaybulletin.declaration_intent.contracts import DeclarationIntentInquiry
from quaybulletin.declaration_intent.service import token_values
from quaybulletin.queue_estimates.contracts import QueueEstimatesFeature
from quaybulletin.desk_postings.contracts import DeskPostingsMatch
from quaybulletin.counter_selection.contracts import CounterSelectionCandidate, CounterSelectionDecisionInput
from quaybulletin.counter_selection.selection import plan


class TestDecision(unittest.TestCase):
    def setUp(self):
        self.settings = load_settings()
        scenario = load_scenario()
        rows = scenario['catalog']['changes'][:3]
        self.candidates = tuple(CounterSelectionCandidate(BulletinEditionsEntry.read(row), DeskPostingsMatch(row['identifier'],(),0.17,0.85),
                                          QueueEstimatesFeature(value,'live',0,None))
                                for row, value in zip(rows, (13, 18, 14)))
        first = scenario['query']
        terms = token_values('夜间窗口')
        self.view = CounterSelectionDecisionInput(DeclarationIntentInquiry('夜间窗口', terms, (), (), (), (), {}), TerminalOpeningDemand.read(first,'reader'),
                                  first['at'],first['limit'],first['subject'],first['request_id'],(),{})

    def decide(self, candidates=None, view=None):
        return plan(self.candidates if candidates is None else candidates, view or self.view, self.settings)

    def test_empty_candidates_have_typed_reason(self):
        self.assertEqual(self.decide(()).reasons, {'no_candidates':1})

    def test_online_business_outcome_from_measured_inputs(self):
        result = self.decide()
        self.assertEqual(result.status, 'counters_open')
        self.assertTrue(result.lines)
        supplied = {item.desk_code:item.entry.available_tickets for item in self.candidates}
        self.assertTrue(all(0 < item.quantity <= supplied[item.candidate.desk_code] for item in result.lines))

    def test_optional_order_is_deterministic(self):
        result = self.decide()
        backwards = self.decide(tuple(reversed(self.candidates)))
        self.assertEqual(backwards, result)

    def test_display_budget_caps_recommendations(self):
        result = self.decide(view=replace(self.view,limit=1))
        self.assertLessEqual(len(result.lines),1)

    def test_domain_edge_changes_actual_recommendation(self):
        short = tuple(replace(item,entry=replace(item.entry,closes_at=self.view.at+420)) for item in self.candidates)
        refused = self.decide(short)
        self.assertEqual(refused.status,'all_desks_close_before_completion')
        self.assertFalse(refused.lines)

    def test_explanation_tracks_the_returned_items(self):
        result = self.decide()
        documents = result.describe()['items']
        observed = {item.desk_code:item.feature.value for item in self.candidates}
        for item in documents:
            self.assertEqual(item['signals']['value'], observed[item['identifier']])
            self.assertTrue(item['reason'])
