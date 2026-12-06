"""Bell-pair registration on the podium (floor) service.

A pair binds exactly two already-created meets before either has opened its
first turn.  Only each meet's plan first turn is eligible for the shared
sound trial.  The registry lives in the floor database; the independent sound
service reads it over HTTP.
"""
import sqlite3
from dataclasses import dataclass

from service import Problem


@dataclass(frozen=True)
class BellPairRecord:
    pair_id: str
    left_meet_id: str
    right_meet_id: str
    left_turn_id: str
    right_turn_id: str

    def to_payload(self):
        return {
            'pair_id': self.pair_id,
            'left_meet_id': self.left_meet_id,
            'right_meet_id': self.right_meet_id,
            'left_turn_id': self.left_turn_id,
            'right_turn_id': self.right_turn_id,
        }


class BellPairRepository:
    def __init__(self, connection):
        self.connection = connection

    def initialize_schema(self):
        self.connection.execute('''
            CREATE TABLE IF NOT EXISTS bell_pairs (
                pair_id TEXT PRIMARY KEY,
                left_meet_id TEXT NOT NULL UNIQUE,
                right_meet_id TEXT NOT NULL UNIQUE,
                left_turn_id TEXT NOT NULL,
                right_turn_id TEXT NOT NULL
            )
        ''')

    def get_pair(self, pair_id):
        row = self.connection.execute(
            'SELECT * FROM bell_pairs WHERE pair_id = ?', (pair_id,)
        ).fetchone()
        return self.from_row(row)

    def get_pair_for_meet(self, meet_id):
        row = self.connection.execute(
            'SELECT * FROM bell_pairs WHERE left_meet_id = ? OR right_meet_id = ?',
            (meet_id, meet_id),
        ).fetchone()
        return self.from_row(row)

    def list_pairs(self):
        rows = self.connection.execute('SELECT * FROM bell_pairs ORDER BY rowid').fetchall()
        return [self.from_row(row) for row in rows]

    def create_pair(self, record):
        self.connection.execute('''
            INSERT INTO bell_pairs
                (pair_id, left_meet_id, right_meet_id, left_turn_id, right_turn_id)
            VALUES (?, ?, ?, ?, ?)
        ''', (
            record.pair_id, record.left_meet_id, record.right_meet_id,
            record.left_turn_id, record.right_turn_id,
        ))
        return record

    @staticmethod
    def from_row(row):
        if row is None:
            return None
        return BellPairRecord(
            pair_id=row['pair_id'],
            left_meet_id=row['left_meet_id'],
            right_meet_id=row['right_meet_id'],
            left_turn_id=row['left_turn_id'],
            right_turn_id=row['right_turn_id'],
        )


def register_bell_pair(floor, pairs, pair_id, left_meet_id, right_meet_id):
    if left_meet_id == right_meet_id:
        raise Problem(409, 'pair_members_equal', 'A bell pair must bind two distinct meets')

    existing = pairs.get_pair(pair_id)
    if existing is not None:
        if (existing.left_meet_id, existing.right_meet_id) != (left_meet_id, right_meet_id):
            raise Problem(
                409, 'pair_identity_conflict',
                'pair_id is already registered with the original members; '
                'swapping left and right or changing members is a parameter change',
            )
        # Original id and original members replay the same registration, even
        # after both meets have opened (or finished) their first turns.
        return 201, existing.to_payload()

    left = floor.get_meet(left_meet_id)
    if left is None:
        raise Problem(404, 'unknown_meet', f'Unknown meet {left_meet_id!r}')
    right = floor.get_meet(right_meet_id)
    if right is None:
        raise Problem(404, 'unknown_meet', f'Unknown meet {right_meet_id!r}')

    if left.current_turn is not None or right.current_turn is not None:
        raise Problem(
            409, 'pair_turns_already_open',
            'Both meets must be unopened when the pair is first registered',
        )

    for meet_id in (left_meet_id, right_meet_id):
        occupied = pairs.get_pair_for_meet(meet_id)
        if occupied is not None:
            raise Problem(
                409, 'meet_already_paired',
                f'Meet {meet_id!r} already belongs to pair {occupied.pair_id!r}',
            )

    left_first = left.plan.turns[0]
    right_first = right.plan.turns[0]
    record = BellPairRecord(
        pair_id=pair_id,
        left_meet_id=left_meet_id,
        right_meet_id=right_meet_id,
        left_turn_id=left_first.turn_id,
        right_turn_id=right_first.turn_id,
    )
    try:
        pairs.create_pair(record)
    except sqlite3.IntegrityError:
        # A concurrent registration raced for the same unique member slot.
        winner = pairs.get_pair(pair_id)
        if winner is not None and (winner.left_meet_id, winner.right_meet_id) == (
            left_meet_id, right_meet_id
        ):
            return 201, winner.to_payload()
        raise Problem(409, 'meet_already_paired', 'One of the meets is already paired') from None
    return 201, record.to_payload()
