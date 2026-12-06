class ConsumerStore:
    def __init__(self, connection):
        self.connection = connection

    def initialize_schema(self):
        self.connection.execute('''
            CREATE TABLE IF NOT EXISTS bell_cursors (
                consumer_id TEXT NOT NULL,
                meet_id TEXT NOT NULL REFERENCES meets(meet_id),
                position INTEGER NOT NULL REFERENCES bells(position),
                PRIMARY KEY (consumer_id, meet_id)
            )
        ''')

    def get_cursor(self, consumer_id, meet_id):
        row = self.connection.execute('''
            SELECT position FROM bell_cursors WHERE consumer_id = ? AND meet_id = ?
        ''', (consumer_id, meet_id)).fetchone()
        return row['position'] if row else 0

    def advance_cursor(self, consumer_id, meet_id, position):
        self.connection.execute('''
            INSERT INTO bell_cursors (consumer_id, meet_id, position) VALUES (?, ?, ?)
            ON CONFLICT (consumer_id, meet_id) DO UPDATE SET position = excluded.position
            WHERE excluded.position > bell_cursors.position
        ''', (consumer_id, meet_id, position))
        return self.get_cursor(consumer_id, meet_id)
