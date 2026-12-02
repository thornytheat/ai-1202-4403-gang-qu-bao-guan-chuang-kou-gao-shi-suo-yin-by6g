from contextlib import contextmanager
from dataclasses import dataclass
from hashlib import sha256
import json
from pathlib import Path
import sqlite3


class Problem(ValueError):
    def __init__(self, code, advisory_detail, shift_status=422):
        super().__init__(advisory_detail)
        self.code = code
        self.status = shift_status


def as_object(slip_value, what):
    if not isinstance(slip_value, dict):
        raise Problem('object_required', f'{what} must be an object')
    return slip_value


def key(slip_value, counter_name, bound=120):
    if not isinstance(slip_value, str) or not slip_value.strip() or len(slip_value) > bound:
        raise Problem('invalid_text', f'{counter_name} must be a non-empty string of at most {bound} characters')
    return slip_value.strip()


def whole(slip_value, counter_name, low=0, high=9_007_199_254_740_991):
    if type(slip_value) is not int or not low <= slip_value <= high:
        raise Problem('invalid_integer', f'{counter_name} must be an integer between {low} and {high}')
    return slip_value


def number(slip_value, counter_name, minimum=0.0, maximum=1e9):
    if type(slip_value) not in (float, int) or not minimum <= slip_value <= maximum:
        raise Problem('invalid_number', f'{counter_name} must be a finite number between {minimum} and {maximum}')
    return float(slip_value)


def many(slip_value, counter_name, bound=3000):
    if not isinstance(slip_value, list) or len(slip_value) > bound:
        raise Problem('invalid_list', f'{counter_name} must be an array of at most {bound} entries')
    return slip_value


def encoded(slip_value):
    return json.dumps(slip_value, ensure_ascii=False, sort_keys=True, separators=(',', ':'), allow_nan=False)


def fingerprint(slip_value):
    return sha256(encoded(slip_value).encode('utf-8')).hexdigest()


@dataclass(frozen=True)
class Edition:
    stream: str
    generation: int
    starts: int
    digest: str
    value: object

    @property
    def marker(self):
        return {'generation': self.generation, 'starts': self.starts, 'digest': self.digest}


SCHEMA = '''
CREATE TABLE IF NOT EXISTS editions (
    stream TEXT NOT NULL, generation INTEGER NOT NULL, starts INTEGER NOT NULL,
    digest TEXT NOT NULL, body TEXT NOT NULL, PRIMARY KEY(stream, generation)
);
CREATE INDEX IF NOT EXISTS editions_effective ON editions(stream, starts, generation);
CREATE TABLE IF NOT EXISTS drafts (
    draft_id TEXT PRIMARY KEY, base INTEGER NOT NULL, body TEXT NOT NULL,
    promoted INTEGER
);
CREATE TABLE IF NOT EXISTS receipts (
    principal TEXT NOT NULL, request_id TEXT NOT NULL, request_digest TEXT NOT NULL,
    result TEXT NOT NULL, PRIMARY KEY(principal, request_id)
);
CREATE TABLE IF NOT EXISTS actions (
    principal TEXT NOT NULL, action_id TEXT NOT NULL, request_id TEXT NOT NULL,
    item_id TEXT NOT NULL, kind TEXT NOT NULL, happened INTEGER NOT NULL, extra TEXT NOT NULL,
    PRIMARY KEY(principal, action_id)
);
CREATE INDEX IF NOT EXISTS actions_item ON actions(item_id, kind, happened);
CREATE TABLE IF NOT EXISTS ticket_holds (
    principal TEXT NOT NULL, request_id TEXT NOT NULL, desk_code TEXT NOT NULL,
    quantity INTEGER NOT NULL, status TEXT NOT NULL, held_at INTEGER NOT NULL,
    expires_at INTEGER NOT NULL, arrived_at INTEGER, released_at INTEGER,
    release_reason TEXT, digest TEXT NOT NULL,
    PRIMARY KEY(principal, request_id, desk_code)
);
CREATE INDEX IF NOT EXISTS ticket_holds_live ON ticket_holds(desk_code, status, expires_at);
'''


class NoticeLedger:
    def __init__(self, path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        connection = self._connect()
        try:
            connection.execute('PRAGMA journal_mode=WAL')
            connection.executescript(SCHEMA)
        finally:
            connection.close()

    def _connect(self):
        connection = sqlite3.connect(self.path, timeout=8, isolation_level=None)
        connection.row_factory = sqlite3.Row
        connection.execute('PRAGMA foreign_keys=ON')
        return connection

    @contextmanager
    def transaction(self, writing=False):
        from contextlib import ExitStack

        connection = self._connect()
        with ExitStack() as hooks:
            hooks.callback(connection.close)
            connection.execute('BEGIN' + (' IMMEDIATE' if writing else ''))
            with connection:
                writer = NoticeJournal(connection)
                yield writer


class NoticeJournal:
    def __init__(self, sql):
        self.sql = sql

    def edition(self, stream, *, at=None, generation=None):
        parameters = [stream]
        clause = 'stream=?'
        if generation is not None:
            clause += ' AND generation=?'
            parameters.append(generation)
        elif at is not None:
            clause += ' AND starts<=?'
            parameters.append(at)
        terminal_book_row = self.sql.execute(f'''SELECT * FROM editions WHERE {clause}
                                   ORDER BY starts DESC, generation DESC LIMIT 1''', parameters).fetchone()
        if terminal_book_row is None:
            return Edition(stream, 0, 0, fingerprint(None), None)
        return Edition(stream, terminal_book_row['generation'], terminal_book_row['starts'], terminal_book_row['digest'], json.loads(terminal_book_row['body']))

    def append(self, stream, expected, effective, slip_value):
        expected = whole(expected, 'expected_generation')
        effective = whole(effective, 'effective_at')
        terminal_book_previous = self.edition(stream)
        if terminal_book_previous.generation != expected:
            raise Problem('stale_generation', f'{stream} head is {terminal_book_previous.generation}', 409)
        if effective < terminal_book_previous.starts:
            raise Problem('regressed_effective_time', f'{stream} starts at {terminal_book_previous.starts}', 409)
        digest = fingerprint(slip_value)
        if digest == terminal_book_previous.digest and effective == terminal_book_previous.starts:
            return terminal_book_previous
        generation = terminal_book_previous.generation + 1
        self.sql.execute('INSERT INTO editions VALUES (?,?,?,?,?)',
                         (stream, generation, effective, digest, encoded(slip_value)))
        return Edition(stream, generation, effective, digest, slip_value)

    def draft(self, counter_reference, base, slip_value):
        old = self.sql.execute('SELECT body,base FROM drafts WHERE draft_id=?',(counter_reference,)).fetchone()
        dispatch_payload = encoded(slip_value)
        if old is None:
            self.sql.execute('INSERT INTO drafts(draft_id,base,body,promoted) VALUES (?,?,?,NULL)',(counter_reference,base,dispatch_payload))
        elif old['base'] != base or old['body'] != dispatch_payload:
            raise Problem('draft_conflict',counter_reference,409)

    def prepared(self, counter_reference):
        terminal_book_row = self.sql.execute('SELECT * FROM drafts WHERE draft_id=?', (counter_reference,)).fetchone()
        if terminal_book_row is None:
            raise Problem('draft_missing', counter_reference, 404)
        return terminal_book_row['base'], json.loads(terminal_book_row['body']), terminal_book_row['promoted']

    def mark_promoted(self, counter_reference, terminal_book_version):
        self.sql.execute('UPDATE drafts SET promoted=? WHERE draft_id=?', (terminal_book_version, counter_reference))

    def receipt(self, broker_principal, request_id):
        counter_record = self.sql.execute('SELECT request_digest,result FROM receipts WHERE principal=:p AND request_id=:r',
                                  {'p':broker_principal,'r':request_id}).fetchone()
        if counter_record is not None:
            return counter_record[0],json.loads(counter_record[1])
        return None


    def save_receipt(self, broker_principal, request_id, digest, declaration_result):
        terminal_book_data = dict(user=broker_principal,ref=request_id,hash=digest,payload=encoded(declaration_result))
        self.sql.execute('INSERT INTO receipts VALUES (:user,:ref,:hash,:payload)',terminal_book_data)


    def action(self, broker_principal, action_id):
        return next((dict(terminal_book_row) for terminal_book_row in self.sql.execute('SELECT * FROM actions WHERE principal=? AND action_id=?',
                                                           (broker_principal,action_id))),None)


    def save_action(self, broker_principal, action_id, request_id, item_id, kind, happened, extra):
        dispatch_form = {'actor':broker_principal,'action':action_id,'request':request_id,'item':item_id,
                    'kind':kind,'at':happened,'body':encoded(extra)}
        self.sql.execute('INSERT INTO actions VALUES (:actor,:action,:request,:item,:kind,:at,:body)',dispatch_form)

    def holds_for_request(self, broker_principal, request_id):
        rows = self.sql.execute('SELECT * FROM ticket_holds WHERE principal=? AND request_id=? ORDER BY desk_code',
                                (broker_principal, request_id)).fetchall()
        return tuple(dict(row) for row in rows)

    def hold(self, broker_principal, request_id, desk_code):
        row = self.sql.execute('SELECT * FROM ticket_holds WHERE principal=? AND request_id=? AND desk_code=?',
                               (broker_principal, request_id, desk_code)).fetchone()
        return dict(row) if row is not None else None

    def insert_hold(self, broker_principal, request_id, desk_code, quantity, held_at, expires_at, digest):
        # The primary key makes the same request_id a no-op retry instead of a second deduction.
        self.sql.execute('''INSERT OR IGNORE INTO ticket_holds
            (principal,request_id,desk_code,quantity,status,held_at,expires_at,arrived_at,released_at,release_reason,digest)
            VALUES (?,?,?,?,'held',?,?,NULL,NULL,NULL,?)''',
            (broker_principal, request_id, desk_code, whole(quantity, 'quantity', 1), held_at, expires_at, digest))
        return self.hold(broker_principal, request_id, desk_code)

    def live_hold_sum(self, desk_code, now):
        row = self.sql.execute('''SELECT COALESCE(SUM(quantity),0) AS taken FROM ticket_holds
            WHERE desk_code=? AND status IN ('held','arrived')''', (desk_code,)).fetchone()
        return row['taken']

    def expired_holds(self, now):
        rows = self.sql.execute('''SELECT * FROM ticket_holds WHERE status='held' AND expires_at<=?
                                   ORDER BY principal,request_id,desk_code''', (now,)).fetchall()
        return tuple(dict(row) for row in rows)

    def mark_timeout(self, now):
        cur = self.sql.execute('''UPDATE ticket_holds SET status='timeout', released_at=?, release_reason='timeout'
                                  WHERE status='held' AND expires_at<=?''', (now, now))
        return cur.rowcount

    def arrive_hold(self, broker_principal, request_id, desk_code, now):
        self.sql.execute('''UPDATE ticket_holds SET status='arrived', arrived_at=?
                            WHERE principal=? AND request_id=? AND desk_code=? AND status='held' ''',
                         (now, broker_principal, request_id, desk_code))
        return self.hold(broker_principal, request_id, desk_code)

    def release_hold(self, broker_principal, request_id, desk_code, now, reason):
        # Only withdrawal (or a timeout sweep) ever returns capacity to the dispatchable pool.
        self.sql.execute('''UPDATE ticket_holds SET status=?, released_at=?, release_reason=?
                            WHERE principal=? AND request_id=? AND desk_code=? AND status IN ('held','arrived')''',
                         (reason, now, reason, broker_principal, request_id, desk_code))
        return self.hold(broker_principal, request_id, desk_code)
