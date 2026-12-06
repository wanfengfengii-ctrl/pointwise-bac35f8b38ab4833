from dataclasses import dataclass


@dataclass(frozen=True)
class TurnClock:
    meet_id: str
    turn_id: str
    original_seconds: int
    observed_at: int
    spoken_seconds: int = 0
    granted_seconds: int = 0
    phase: str = 'speaking'
    appeal_id: str | None = None


@dataclass(frozen=True)
class BellEvent:
    position: int
    meet_id: str
    turn_id: str
    finished_at: int
    spoken_seconds: int
    granted_seconds: int


@dataclass(frozen=True)
class RulingReceipt:
    meet_id: str
    turn_id: str
    appeal_id: str
    kind: str
    seconds: int
    applied_at: int


def bell_from_row(row):
    if row is None:
        return None
    return BellEvent(
        row['position'], row['meet_id'], row['turn_id'], int(row['finished_at']),
        int(row['spoken_seconds']), int(row['granted_seconds']),
    )


class ClockRepository:
    def __init__(self, connection):
        self.connection = connection

    def initialize_schema(self):
        self.connection.execute('''
            CREATE TABLE IF NOT EXISTS turn_clocks (
                meet_id TEXT NOT NULL,
                turn_id TEXT NOT NULL,
                original_seconds TEXT NOT NULL,
                observed_at TEXT NOT NULL,
                spoken_seconds TEXT NOT NULL,
                granted_seconds TEXT NOT NULL,
                phase TEXT NOT NULL CHECK (phase IN ('speaking', 'paused', 'finished')),
                appeal_id TEXT,
                PRIMARY KEY (meet_id, turn_id),
                FOREIGN KEY (meet_id, turn_id) REFERENCES turn_openings(meet_id, turn_id)
            )
        ''')
        self.connection.execute('''
            CREATE TABLE IF NOT EXISTS applied_rulings (
                meet_id TEXT NOT NULL,
                turn_id TEXT NOT NULL,
                appeal_id TEXT NOT NULL,
                kind TEXT NOT NULL,
                seconds TEXT NOT NULL,
                applied_at TEXT NOT NULL,
                PRIMARY KEY (meet_id, turn_id),
                FOREIGN KEY (meet_id, turn_id) REFERENCES turn_clocks(meet_id, turn_id)
            )
        ''')
        self.connection.execute('''
            CREATE TABLE IF NOT EXISTS bells (
                position INTEGER PRIMARY KEY AUTOINCREMENT,
                meet_id TEXT NOT NULL,
                turn_id TEXT NOT NULL,
                finished_at TEXT NOT NULL,
                spoken_seconds TEXT NOT NULL,
                granted_seconds TEXT NOT NULL,
                UNIQUE (meet_id, turn_id),
                FOREIGN KEY (meet_id, turn_id) REFERENCES turn_clocks(meet_id, turn_id)
            )
        ''')
        self.connection.execute('CREATE INDEX IF NOT EXISTS bells_by_meet ON bells (meet_id, position)')

    def create_turn(self, clock):
        self.connection.execute('''
            INSERT INTO turn_clocks
                (meet_id, turn_id, original_seconds, observed_at, spoken_seconds, granted_seconds, phase, appeal_id)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        ''', (
            clock.meet_id, clock.turn_id, str(clock.original_seconds), str(clock.observed_at),
            str(clock.spoken_seconds), str(clock.granted_seconds), clock.phase, clock.appeal_id,
        ))

    def get_turn(self, meet_id, turn_id):
        row = self.connection.execute(
            'SELECT * FROM turn_clocks WHERE meet_id = ? AND turn_id = ?', (meet_id, turn_id)
        ).fetchone()
        if row is None:
            return None
        return TurnClock(
            meet_id, turn_id, int(row['original_seconds']), int(row['observed_at']),
            int(row['spoken_seconds']), int(row['granted_seconds']), row['phase'], row['appeal_id'],
        )

    def save_turn(self, clock):
        self.connection.execute('''
            UPDATE turn_clocks SET observed_at = ?, spoken_seconds = ?, granted_seconds = ?, phase = ?, appeal_id = ?
            WHERE meet_id = ? AND turn_id = ?
        ''', (
            str(clock.observed_at), str(clock.spoken_seconds), str(clock.granted_seconds),
            clock.phase, clock.appeal_id, clock.meet_id, clock.turn_id,
        ))

    def get_applied_ruling(self, meet_id, turn_id, appeal_id):
        row = self.connection.execute('''
            SELECT kind, seconds, applied_at FROM applied_rulings
            WHERE meet_id = ? AND turn_id = ? AND appeal_id = ?
        ''', (meet_id, turn_id, appeal_id)).fetchone()
        if row is None:
            return None
        return RulingReceipt(meet_id, turn_id, appeal_id, row['kind'], int(row['seconds']), int(row['applied_at']))

    def record_applied_ruling(self, receipt):
        self.connection.execute('''
            INSERT INTO applied_rulings (meet_id, turn_id, appeal_id, kind, seconds, applied_at)
            VALUES (?, ?, ?, ?, ?, ?)
        ''', (
            receipt.meet_id, receipt.turn_id, receipt.appeal_id, receipt.kind,
            str(receipt.seconds), str(receipt.applied_at),
        ))

    def insert_terminal(self, clock):
        self.connection.execute('''
            INSERT INTO bells (meet_id, turn_id, finished_at, spoken_seconds, granted_seconds)
            VALUES (?, ?, ?, ?, ?)
        ''', (
            clock.meet_id, clock.turn_id, str(clock.observed_at),
            str(clock.spoken_seconds), str(clock.granted_seconds),
        ))

    def get_terminal(self, meet_id, turn_id):
        row = self.connection.execute(
            'SELECT * FROM bells WHERE meet_id = ? AND turn_id = ?', (meet_id, turn_id)
        ).fetchone()
        return bell_from_row(row)

    def get_terminal_at_position(self, position):
        row = self.connection.execute('SELECT * FROM bells WHERE position = ?', (str(position),)).fetchone()
        return bell_from_row(row)

    def list_terminals_after(self, meet_id, after):
        rows = self.connection.execute(
            'SELECT * FROM bells WHERE meet_id = ? AND position > ? ORDER BY position', (meet_id, after)
        )
        return [bell_from_row(row) for row in rows]
