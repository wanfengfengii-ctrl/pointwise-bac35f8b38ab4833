import json

from format.turn_plan import TurnPlan


class FormatRepository:
    def __init__(self, connection):
        self.connection = connection

    def initialize_schema(self):
        self.connection.execute('''
            CREATE TABLE IF NOT EXISTS format_versions (
                version INTEGER PRIMARY KEY, turns TEXT NOT NULL
            )
        ''')
        self.connection.execute('''
            CREATE TABLE IF NOT EXISTS standard_format (
                singleton INTEGER PRIMARY KEY CHECK (singleton = 1),
                version INTEGER NOT NULL REFERENCES format_versions(version)
            )
        ''')

    def store_version(self, plan):
        cursor = self.connection.execute(
            'INSERT INTO format_versions (turns) VALUES (?)',
            (json.dumps(plan.to_payload()),),
        )
        return cursor.lastrowid

    def get_version(self, version):
        row = self.connection.execute(
            'SELECT turns FROM format_versions WHERE version = ?', (str(version),)
        ).fetchone()
        return TurnPlan.from_payload(json.loads(row['turns'])) if row else None

    def list_versions(self):
        rows = self.connection.execute('SELECT version FROM format_versions ORDER BY version')
        return [row['version'] for row in rows]

    def standard_version(self):
        row = self.connection.execute('SELECT version FROM standard_format WHERE singleton = 1').fetchone()
        return row['version'] if row else None

    def initialize_standard_version(self, plan):
        version = self.standard_version()
        if version is None:
            version = self.store_version(plan)
            self.connection.execute('INSERT INTO standard_format VALUES (1, ?)', (version,))
        return version
