from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from quaybulletin.desk import NoticeDesk
from quaybulletin.fixtures import load_scenario, load_settings, stage_initial
from quaybulletin.storage import Problem
from quaybulletin.bulletin_editions.contracts import BulletinEditionsEntry
from quaybulletin.terminal_opening.contracts import TerminalOpeningDemand
from quaybulletin.declaration_intent.contracts import DeclarationIntentInquiry
from quaybulletin.declaration_intent.service import token_values
from quaybulletin.queue_estimates.contracts import QueueEstimatesFeature
from quaybulletin.desk_postings.contracts import DeskPostingsMatch
from quaybulletin.counter_selection.contracts import CounterSelectionCandidate, CounterSelectionDecisionInput
from quaybulletin.counter_selection.selection import plan, projected_finish


class TicketQuotaTest(unittest.TestCase):
    def setUp(self):
        self.tmp = TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.settings = load_settings()
        self.sample = load_scenario()
        self.now = self.sample['query']['at']
        self.desk = NoticeDesk(Path(self.tmp.name) / 'tickets.sqlite3', self.settings, lambda: self.now)
        stage_initial(self.desk, self.sample)
        base = dict(self.sample['query'])
        base.pop('at')  # live requests use the controllable clock
        self.base = base

    def search(self, **overrides):
        return self.desk.search(self.base | overrides, 'reader')

    def hold_count(self):
        with self.desk.ledger.transaction() as tx:
            return tx.sql.execute('SELECT COUNT(*) FROM ticket_holds').fetchone()[0]

    def test_live_dispatch_hard_holds_and_deducts_remaining(self):
        result = self.search(request_id='r1', amount=1)
        self.assertEqual(result['outcome'], 'counters_open')
        hold = result['details']['ticket_holds'][0]
        self.assertEqual(hold['status'], 'held')
        self.assertEqual(hold['quantity'], 1)
        desk_code = hold['identifier']
        # The catalog seat is now consumed by the hard lock.
        self.assertEqual(result['details']['remaining_tickets'][desk_code],
                         self._capacity(desk_code) - 1)

    def _capacity(self, desk_code):
        with self.desk.ledger.transaction() as tx:
            entries = self.desk.catalog.at(tx, self.now)[1]
        return next(e.available_tickets for e in entries if e.desk_code == desk_code)

    def test_same_request_id_retry_never_double_deducts(self):
        first = self.search(request_id='r1', amount=1)
        second = self.search(request_id='r1', amount=1)
        self.assertEqual(first, second)
        self.assertEqual(self.hold_count(), 1)

    def test_concurrent_retries_create_a_single_hold(self):
        with ThreadPoolExecutor(max_workers=4) as pool:
            replies = list(pool.map(lambda _: self.search(request_id='race', amount=1), range(4)))
        self.assertTrue(all(r == replies[0] for r in replies))
        self.assertEqual(self.hold_count(), 1)

    def test_dossier_rejected_when_no_desk_holds_enough_remaining(self):
        # North district has notice-north (5) and notice-west (5).
        self.search(request_id='n4', amount=4, district='北区')   # north 5 -> 1
        self.search(request_id='w3', amount=3, district='北区')   # west  5 -> 2
        with self.assertRaises(Problem) as raised:
            self.search(request_id='too-big', amount=3, district='北区')
        self.assertEqual(raised.exception.code, 'insufficient_tickets_remaining')
        # The refused request created no hold and consumed nothing.
        with self.assertRaises(Problem):
            self.desk.ticket_holds('reader', 'too-big')

    def test_arrival_keeps_the_seat_occupied(self):
        result = self.search(request_id='arr', amount=2, district='北区')
        desk_code = result['details']['ticket_holds'][0]['identifier']
        receipt = self.desk.ticket_arrival('reader',
                                           {'request_id': 'arr', 'desk_code': desk_code, 'quantity': 2})
        self.assertEqual(receipt['status'], 'arrived')
        self.assertEqual(receipt['remaining'], self._capacity(desk_code) - 2)

    def test_withdrawal_returns_capacity_to_pool(self):
        result = self.search(request_id='wd', amount=3, district='北区')
        desk_code = result['details']['ticket_holds'][0]['identifier']
        receipt = self.desk.ticket_withdrawal('reader', {'request_id': 'wd', 'desk_code': desk_code})
        self.assertEqual(receipt['status'], 'withdrawn')
        self.assertEqual(receipt['release_reason'], 'withdrawn')
        self.assertEqual(receipt['remaining'], self._capacity(desk_code))

    def test_timeout_sweep_releases_only_held_seats(self):
        held = self.search(request_id='held', amount=1, district='北区')
        arrived_req = self.search(request_id='arr', amount=1, district='北区')
        arrived_desk = arrived_req['details']['ticket_holds'][0]['identifier']
        self.desk.ticket_arrival('reader', {'request_id': 'arr', 'desk_code': arrived_desk})
        self.now += self.settings['ticket_hold_ttl'] + 1
        later = self.search(request_id='after-ttl', amount=1)
        released = {h['identifier']: h['status'] for h in later['details']['timeout_releases']}
        self.assertIn(held['details']['ticket_holds'][0]['identifier'], released)
        # An arrived ticket is not forfeited by the in-transit timeout sweep.
        view = {h['identifier']: h['status'] for h in self.desk.ticket_holds('reader', 'arr')['holds']}
        self.assertEqual(view[arrived_desk], 'arrived')

    def test_ruling_retain_keeps_lock_release_returns_capacity(self):
        result = self.search(request_id='inbound', amount=1, district='北区')
        desk_code = result['details']['ticket_holds'][0]['identifier']
        keep = self.desk.ticket_ruling('reader', {
            'request_id': 'inbound', 'desk_code': desk_code, 'decision': 'retain',
            'basis': 'onsite_can_finish', 'detail': '现场可在关台前办完，保留末班占位'})
        self.assertTrue(keep['retained'])
        self.assertEqual(keep['status'], 'held')
        self.assertEqual(keep['basis'], 'onsite_can_finish')
        gone = self.desk.ticket_ruling('reader', {
            'request_id': 'inbound', 'desk_code': desk_code, 'decision': 'release',
            'basis': 'cannot_finish_before_close', 'detail': '末班无法办完，释放占位'})
        self.assertFalse(gone['retained'])
        self.assertEqual(gone['status'], 'timeout')
        self.assertEqual(gone['release_reason'], 'timeout')
        self.assertEqual(gone['remaining'], self._capacity(desk_code))
        with self.assertRaises(Problem) as raised:
            self.desk.ticket_ruling('reader', {
                'request_id': 'inbound', 'desk_code': desk_code, 'decision': 'release',
                'basis': 'x', 'detail': 'y'})
        self.assertEqual(raised.exception.code, 'hold_not_in_transit')

    def test_historical_query_does_not_reserve_tickets(self):
        as_of = self.now
        self.now += 500  # advance the live clock past the requested as-of time
        historical = dict(self.base, request_id='past', at=as_of)
        result = self.desk.search(historical, 'reader')
        self.assertEqual(result['outcome'], 'counters_open')
        self.assertNotIn('ticket_holds', result['details'])
        self.assertEqual(self.hold_count(), 0)


class MultiTicketDurationTest(unittest.TestCase):
    def setUp(self):
        self.settings = load_settings()
        scenario = load_scenario()
        self.at = scenario['query']['at']
        row = scenario['catalog']['changes'][0]
        self.queue_min = 13.0
        # One ticket finishes before closing; two accumulated tickets do not.
        self.closes = self.at + round(self.queue_min * 60) + 2 * self.settings['service_seconds']
        self.entry = replace(BulletinEditionsEntry.read(row),
                             closes_at=self.closes, available_tickets=10)
        self.candidate = CounterSelectionCandidate(
            self.entry, DeskPostingsMatch(self.entry.desk_code, (), 0.9, 1.0),
            QueueEstimatesFeature(self.queue_min, 'live', 0, None))
        terms = token_values('夜间窗口')
        self.inquiry = DeclarationIntentInquiry('夜间窗口', terms, (), (), (), (), {})

    def view(self, amount):
        demand = TerminalOpeningDemand(None, None, amount, None, 'reader')
        return CounterSelectionDecisionInput(self.inquiry, demand, self.at, 4, 's', 'r', (), {})

    def test_service_time_accumulates_per_ticket(self):
        one = plan((self.candidate,), self.view(1), self.settings, {self.entry.desk_code: 10})
        two = plan((self.candidate,), self.view(2), self.settings, {self.entry.desk_code: 10})
        self.assertEqual(one.status, 'counters_open')
        self.assertEqual(two.status, 'all_desks_close_before_completion')
        self.assertLess(projected_finish(self.candidate, self.at, self.settings, 1), self.closes)
        self.assertGreaterEqual(projected_finish(self.candidate, self.at, self.settings, 2), self.closes)

    def test_plan_rejects_partial_capacity_instead_of_splitting(self):
        # Only 2 seats remain but the dossier needs 4: no desk-level cobbling together.
        decision = plan((self.candidate,), self.view(4), self.settings, {self.entry.desk_code: 2})
        self.assertEqual(decision.status, 'insufficient_tickets_remaining')
        self.assertEqual(decision.lines, ())


if __name__ == '__main__':
    unittest.main()
