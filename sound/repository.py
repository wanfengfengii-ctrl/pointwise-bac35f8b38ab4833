"""Persistent storage for the shared sound amplifier.

The sound database is independent from the floor database.  It records:

* one row per accepted ring request (the client supplied ``request_id``),
  bound to its original parameters;
* one row per actual sounding event (``rings``), with a stable ``ring_id``;
* the original floor bells covered by each sounding (``ring_bells``).

A floor bell position is covered by at most one sounding, which is the
database-level guarantee that an already covered original bell always
reclaims the same original receipt.
"""
from dataclasses import dataclass


@dataclass(frozen=True)
class RingRequestRecord:
    request_id: str
    pair_id: str
    meet_id: str
    position: int
    status: str
    ring_id: str | None


@dataclass(frozen=True)
class CoveredBell:
    ring_id: str
    position: int
    meet_id: str
    turn_id: str
    finished_at: int


class SoundRepository:
    def __init__(self, connection):
        self.connection = connection

    def initialize_schema(self):
        self.connection.execute('''
            CREATE TABLE IF NOT EXISTS ring_requests (
                request_id TEXT PRIMARY KEY,
                pair_id TEXT NOT NULL,
                meet_id TEXT NOT NULL,
                position INTEGER NOT NULL,
                status TEXT NOT NULL CHECK (status IN ('pending', 'succeeded')),
                ring_id TEXT
            )
        ''')
        self.connection.execute('''
            CREATE TABLE IF NOT EXISTS rings (
                ring_id TEXT PRIMARY KEY,
                pair_id TEXT NOT NULL,
                finished_at INTEGER NOT NULL,
                seq INTEGER NOT NULL UNIQUE
            )
        ''')
        self.connection.execute('''
            CREATE TABLE IF NOT EXISTS ring_bells (
                ring_id TEXT NOT NULL REFERENCES rings(ring_id),
                position INTEGER NOT NULL UNIQUE,
                meet_id TEXT NOT NULL,
                turn_id TEXT NOT NULL,
                finished_at INTEGER NOT NULL,
                PRIMARY KEY (ring_id, position)
            )
        ''')
        self.connection.execute(
            'CREATE INDEX IF NOT EXISTS ring_bells_by_ring ON ring_bells (ring_id, position)'
        )

    def get_request(self, request_id):
        row = self.connection.execute(
            'SELECT * FROM ring_requests WHERE request_id = ?', (request_id,)
        ).fetchone()
        if row is None:
            return None
        return RingRequestRecord(
            request_id=row['request_id'],
            pair_id=row['pair_id'],
            meet_id=row['meet_id'],
            position=int(row['position']),
            status=row['status'],
            ring_id=row['ring_id'],
        )

    def insert_pending(self, request_id, pair_id, meet_id, position):
        self.connection.execute('''
            INSERT INTO ring_requests (request_id, pair_id, meet_id, position, status)
            VALUES (?, ?, ?, ?, 'pending')
            ON CONFLICT(request_id) DO NOTHING
        ''', (request_id, pair_id, meet_id, position))

    def bind_success(self, request_id, pair_id, meet_id, position, ring_id):
        self.connection.execute('''
            INSERT INTO ring_requests
                (request_id, pair_id, meet_id, position, status, ring_id)
            VALUES (?, ?, ?, ?, 'succeeded', ?)
            ON CONFLICT(request_id) DO UPDATE SET
                pair_id = excluded.pair_id,
                meet_id = excluded.meet_id,
                position = excluded.position,
                status = 'succeeded',
                ring_id = excluded.ring_id
        ''', (request_id, pair_id, meet_id, position, ring_id))

    def create_ring(self, pair_id, finished_at):
        seq = int(self.connection.execute(
            'SELECT COALESCE(MAX(seq), 0) + 1 FROM rings'
        ).fetchone()[0])
        ring_id = f'ring-{seq}'
        self.connection.execute('''
            INSERT INTO rings (ring_id, pair_id, finished_at, seq)
            VALUES (?, ?, ?, ?)
        ''', (ring_id, pair_id, finished_at, seq))
        return ring_id

    def add_covered_bell(self, ring_id, position, meet_id, turn_id, finished_at):
        self.connection.execute('''
            INSERT INTO ring_bells (ring_id, position, meet_id, turn_id, finished_at)
            VALUES (?, ?, ?, ?, ?)
        ''', (ring_id, position, meet_id, turn_id, finished_at))

    def get_coverage(self, position):
        row = self.connection.execute(
            'SELECT * FROM ring_bells WHERE position = ?', (position,)
        ).fetchone()
        if row is None:
            return None
        return CoveredBell(
            ring_id=row['ring_id'],
            position=int(row['position']),
            meet_id=row['meet_id'],
            turn_id=row['turn_id'],
            finished_at=int(row['finished_at']),
        )

    def get_ring_finished_at(self, ring_id):
        row = self.connection.execute(
            'SELECT finished_at FROM rings WHERE ring_id = ?', (ring_id,)
        ).fetchone()
        return int(row['finished_at']) if row else None

    def list_covered_bells(self, ring_id):
        rows = self.connection.execute(
            'SELECT * FROM ring_bells WHERE ring_id = ? ORDER BY position', (ring_id,)
        ).fetchall()
        return [
            {
                'meet_id': row['meet_id'],
                'turn_id': row['turn_id'],
                'position': int(row['position']),
            }
            for row in rows
        ]

    def receipt(self, ring_id):
        finished_at = self.get_ring_finished_at(ring_id)
        if finished_at is None:
            return None
        return {
            'ring_id': ring_id,
            'finished_at': finished_at,
            'bells': self.list_covered_bells(ring_id),
        }

    def count_rings(self):
        return int(self.connection.execute('SELECT COUNT(*) FROM rings').fetchone()[0])
