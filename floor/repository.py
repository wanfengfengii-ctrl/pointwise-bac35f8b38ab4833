import json
from dataclasses import asdict, dataclass

from format.turn_plan import TurnPlan
from service import Problem


@dataclass(frozen=True)
class TurnOpening:
    turn_id: str
    previous_turn: str | None
    opened_at: int


@dataclass(frozen=True)
class MeetRecord:
    meet_id: str
    version: int
    plan: TurnPlan
    openings: tuple[TurnOpening, ...]
    summary: dict | None

    @property
    def current_turn(self):
        return self.openings[-1].turn_id if self.openings else None

    def to_payload(self):
        return {
            'meet_id': self.meet_id,
            'version': self.version,
            'turns': self.plan.to_payload(),
            'current_turn': self.current_turn,
            'openings': [asdict(opening) for opening in self.openings],
            'phase': 'closed' if self.summary is not None else 'open',
            'summary': self.summary,
        }


class FloorRepository:
    def __init__(self, connection):
        self.connection = connection

    def initialize_schema(self):
        self.connection.execute('''
            CREATE TABLE IF NOT EXISTS meets (
                meet_id TEXT PRIMARY KEY,
                version INTEGER NOT NULL REFERENCES format_versions(version),
                turns TEXT NOT NULL,
                summary TEXT
            )
        ''')
        self.connection.execute('''
            CREATE TABLE IF NOT EXISTS turn_openings (
                meet_id TEXT NOT NULL REFERENCES meets(meet_id),
                turn_id TEXT NOT NULL,
                ordinal INTEGER NOT NULL,
                previous_turn TEXT,
                opened_at TEXT NOT NULL,
                PRIMARY KEY (meet_id, turn_id),
                UNIQUE (meet_id, ordinal)
            )
        ''')

    def create_meet(self, meet_id, version, plan):
        self.connection.execute(
            'INSERT INTO meets (meet_id, version, turns) VALUES (?, ?, ?)',
            (meet_id, version, json.dumps(plan.to_payload())),
        )
        return MeetRecord(meet_id, version, plan, (), None)

    def get_meet(self, meet_id):
        row = self.connection.execute('SELECT * FROM meets WHERE meet_id = ?', (meet_id,)).fetchone()
        if row is None:
            return None
        openings = self.connection.execute('''
            SELECT turn_id, previous_turn, opened_at FROM turn_openings
            WHERE meet_id = ? ORDER BY ordinal
        ''', (meet_id,))
        return MeetRecord(
            meet_id,
            row['version'],
            TurnPlan.from_payload(json.loads(row['turns'])),
            tuple(TurnOpening(item['turn_id'], item['previous_turn'], int(item['opened_at'])) for item in openings),
            json.loads(row['summary']) if row['summary'] is not None else None,
        )

    def require_meet(self, meet_id):
        meet = self.get_meet(meet_id)
        if meet is None:
            raise Problem(404, 'unknown_meet')
        return meet

    def record_turn_opened(self, meet, turn_id, at):
        self.connection.execute('''
            INSERT INTO turn_openings (meet_id, turn_id, ordinal, previous_turn, opened_at)
            VALUES (?, ?, ?, ?, ?)
        ''', (meet.meet_id, turn_id, len(meet.openings), meet.current_turn, str(at)))

    def save_closeout(self, meet_id, summary):
        self.connection.execute('UPDATE meets SET summary = ? WHERE meet_id = ?', (json.dumps(summary), meet_id))
