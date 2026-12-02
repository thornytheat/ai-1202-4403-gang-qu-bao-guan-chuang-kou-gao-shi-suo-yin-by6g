from ..storage import Problem
from .contracts import ArrivalSlip, Ruling, TicketHold


class TicketQuotaLedger:
    """Hard ticket accounting.

    Capacity is the catalog ``capacity`` minus every live hold (``held`` in transit
    and ``arrived`` at the counter). Only a withdrawal or a timeout sweep ever moves
    a seat back into the dispatchable pool.
    """

    def __init__(self, settings):
        self.settings = settings

    def ttl(self):
        return int(self.settings.get('ticket_hold_ttl', 1800))

    def remaining(self, journal, entry, now):
        return entry.available_tickets - journal.live_hold_sum(entry.desk_code, now)

    def sweep_timeouts(self, journal, now):
        expired = journal.expired_holds(now)
        if expired:
            journal.mark_timeout(now)
        return tuple(TicketHold.from_row(row) for row in expired)

    def reserve(self, journal, broker, request_id, lines, at, now, digest):
        """Create hard holds for a freshly decided plan, inside the search transaction.

        Historical (as-of) searches never reserve capacity. Retries reuse the stored
        receipt and therefore never reach this method.
        """
        if at != now:
            return ()
        created = []
        for line in lines:
            row = journal.insert_hold(broker, request_id, line.candidate.desk_code, line.quantity,
                                      now, now + self.ttl(), digest)
            created.append(TicketHold.from_row(row))
        return tuple(created)

    def holds_view(self, journal, broker, request_id):
        rows = journal.holds_for_request(broker, request_id)
        if not rows:
            raise Problem('hold_missing', 'no ticket hold for this reader and request', 404)
        return tuple(TicketHold.from_row(row) for row in rows)

    def _live_hold(self, journal, broker, slip):
        hold = journal.hold(broker, slip.request_id, slip.desk_code)
        if hold is None:
            raise Problem('hold_missing', 'the named desk was never held by this request', 404)
        ticket = TicketHold.from_row(hold)
        if not ticket.live:
            raise Problem('hold_not_active', f'ticket is already {ticket.status}', 409)
        return ticket

    def arrive(self, journal, broker, raw, now):
        slip = ArrivalSlip.read(raw)
        ticket = self._live_hold(journal, broker, slip)
        if slip.quantity is not None and slip.quantity != ticket.quantity:
            raise Problem('quantity_mismatch', 'arrival quantity must match the held quantity', 422)
        result = TicketHold.from_row(journal.arrive_hold(broker, slip.request_id, slip.desk_code, now))
        return {'request_id': slip.request_id, 'identifier': slip.desk_code, 'status': result.status,
                'quantity': result.quantity, 'arrived_at': result.arrived_at}

    def withdraw(self, journal, broker, raw, now):
        slip = ArrivalSlip.read(raw)
        ticket = self._live_hold(journal, broker, slip)
        if slip.quantity is not None and slip.quantity != ticket.quantity:
            raise Problem('quantity_mismatch', 'withdrawal quantity must match the held quantity', 422)
        result = TicketHold.from_row(journal.release_hold(broker, slip.request_id, slip.desk_code, now, 'withdrawn'))
        return {'request_id': ticket.request_id, 'identifier': slip.desk_code, 'status': result.status,
                'quantity': result.quantity, 'released_at': result.released_at,
                'release_reason': result.release_reason}

    def rule(self, journal, broker, raw, now):
        """Bulletin-entry ruling over an in-transit (held) seat.

        The bulletin entry decides the occupancy policy from on-site handling
        conditions. Seats that can still be processed before closing keep the lock;
        seats that cannot finish in time are released as a timeout-class forfeiture
        so the last-shift capacity can be re-dispatched.
        """
        slip = ArrivalSlip.read(raw)
        hold = journal.hold(broker, slip.request_id, slip.desk_code)
        if hold is None:
            raise Problem('hold_missing', 'the named desk was never held by this request', 404)
        ticket = TicketHold.from_row(hold)
        if ticket.status != 'held':
            raise Problem('hold_not_in_transit', f'ruling applies only to held tickets, current={ticket.status}', 409)
        ruling = Ruling.read(raw)
        if ruling.decision == 'retain':
            return self._ruling_receipt(ticket, ruling, now, retained=True)
        result = TicketHold.from_row(journal.release_hold(broker, slip.request_id, slip.desk_code, now, 'timeout'))
        return self._ruling_receipt(result, ruling, now, retained=False)

    def _ruling_receipt(self, ticket, ruling, now, retained):
        return {'request_id': ticket.request_id, 'identifier': ticket.desk_code, 'status': ticket.status,
                'quantity': ticket.quantity, 'decision': ruling.decision,
                'basis': ruling.basis, 'detail': ruling.detail,
                'ruled_at': now, 'retained': retained, 'release_reason': ticket.release_reason}
