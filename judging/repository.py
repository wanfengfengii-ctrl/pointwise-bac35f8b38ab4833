from dataclasses import dataclass

from service import Problem


@dataclass(frozen=True)
class AppealRecord:
    meet_id: str
    turn_id: str
    appeal_id: str
    reason: str
    status: str
    ruling_kind: str | None
    ruling_seconds: int | None
    ruling_delivered: bool
    rejection_status: int | None
    rejection_code: str | None

    def identity(self):
        return {'meet_id': self.meet_id, 'turn_id': self.turn_id, 'appeal_id': self.appeal_id}

    def to_payload(self):
        ruling = None
        if self.ruling_kind is not None:
            ruling = {'kind': self.ruling_kind, 'seconds': self.ruling_seconds}
        rejection = None
        if self.rejection_code is not None:
            rejection = {'status': self.rejection_status, 'error': self.rejection_code}
        return {
            **self.identity(),
            'reason': self.reason,
            'status': self.status,
            'admission_delivered': self.status == 'admitted',
            'ruling': ruling,
            'ruling_delivered': self.ruling_delivered,
            'rejection': rejection,
        }

    @classmethod
    def from_row(cls, row):
        if row is None:
            return None
        values = dict(row)
        if values['ruling_seconds'] is not None:
            values['ruling_seconds'] = int(values['ruling_seconds'])
        values['ruling_delivered'] = bool(values['ruling_delivered'])
        return cls(**values)


class JudgingRepository:
    def __init__(self, connection):
        self.connection = connection

    def initialize_schema(self):
        self.connection.execute('''
            CREATE TABLE IF NOT EXISTS appeals (
                appeal_id TEXT PRIMARY KEY,
                meet_id TEXT NOT NULL,
                turn_id TEXT NOT NULL,
                reason TEXT NOT NULL,
                status TEXT NOT NULL CHECK (status IN ('pending', 'admitted', 'rejected')),
                ruling_kind TEXT,
                ruling_seconds TEXT,
                ruling_delivered INTEGER NOT NULL DEFAULT 0,
                rejection_status INTEGER,
                rejection_code TEXT
            )
        ''')
        self.connection.execute('''
            CREATE UNIQUE INDEX IF NOT EXISTS one_active_appeal_per_turn
            ON appeals (meet_id, turn_id) WHERE status IN ('pending', 'admitted')
        ''')

    def get_appeal(self, appeal_id):
        row = self.connection.execute('SELECT * FROM appeals WHERE appeal_id = ?', (appeal_id,)).fetchone()
        return AppealRecord.from_row(row)

    def require_appeal(self, meet_id, turn_id, appeal_id):
        record = self.get_appeal(appeal_id)
        if record is None:
            raise Problem(404, 'unknown_appeal')
        if (record.meet_id, record.turn_id) != (meet_id, turn_id):
            raise Problem(409, 'appeal_identity_conflict')
        return record

    def get_admitted_for_turn(self, meet_id, turn_id):
        row = self.connection.execute('''
            SELECT * FROM appeals WHERE meet_id = ? AND turn_id = ? AND status = 'admitted'
        ''', (meet_id, turn_id)).fetchone()
        return AppealRecord.from_row(row)

    def get_pending_for_turn(self, meet_id, turn_id):
        row = self.connection.execute('''
            SELECT * FROM appeals WHERE meet_id = ? AND turn_id = ? AND status = 'pending'
        ''', (meet_id, turn_id)).fetchone()
        return AppealRecord.from_row(row)

    def insert_admission(self, meet_id, turn_id, appeal_id, reason):
        self.connection.execute('''
            INSERT INTO appeals (appeal_id, meet_id, turn_id, reason, status) VALUES (?, ?, ?, ?, 'pending')
        ''', (appeal_id, meet_id, turn_id, reason))
        return self.get_appeal(appeal_id)

    def reject_admission(self, appeal_id, status, code):
        self.connection.execute('''
            UPDATE appeals SET status = 'rejected', rejection_status = ?, rejection_code = ?
            WHERE appeal_id = ? AND status = 'pending'
        ''', (status, code, appeal_id))

    def store_ruling(self, appeal_id, kind, seconds):
        self.connection.execute('''
            UPDATE appeals SET ruling_kind = ?, ruling_seconds = ? WHERE appeal_id = ? AND ruling_kind IS NULL
        ''', (kind, str(seconds), appeal_id))
        return self.get_appeal(appeal_id)

    def mark_fact_delivered(self, appeal_id, fact):
        if fact == 'admission':
            self.connection.execute("UPDATE appeals SET status = 'admitted' WHERE appeal_id = ? AND status = 'pending'", (appeal_id,))
        elif fact == 'ruling':
            self.connection.execute('''
                UPDATE appeals SET ruling_delivered = 1
                WHERE appeal_id = ? AND status = 'admitted' AND ruling_kind IS NOT NULL
            ''', (appeal_id,))
        else:
            raise ValueError(f'Unknown appeal fact: {fact}')
        return self.get_appeal(appeal_id)

    def list_pending_facts(self, record):
        if record.status == 'pending':
            return ('admission',)
        if record.status == 'admitted' and record.ruling_kind is not None and not record.ruling_delivered:
            return ('ruling',)
        return ()
