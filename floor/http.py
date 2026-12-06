import argparse
from dataclasses import asdict
from http.server import ThreadingHTTPServer

from clock.appeal_effects import apply_ruling, register_admitted_appeal
from clock.lifecycle import advance_clock
from clock.repository import ClockRepository
from floor.bell_pairs import BellPairRepository, register_bell_pair
from floor.closeout import close_meet
from floor.opener import open_meet
from floor.repository import FloorRepository
from floor.sequence import start_turn
from format.fixtures import initialize_standard_format
from format.publication import publish_format
from format.repository import FormatRepository
from judging.decisions import validate_ruling
from presentation.bell_feed import ack_bell, read_bell
from presentation.consumer_store import ConsumerStore
from presentation.display import read_display
from service import Database, JsonHandler, Problem


TURN = ('meet_id', 'turn_id')
APPEAL = (*TURN, 'appeal_id')


class FloorRequestHandler(JsonHandler):
    text_fields = JsonHandler.text_fields | {
        'pair_id', 'left_meet_id', 'right_meet_id',
    }
    routes = {
        ('POST', '/formats'): ('publish', ('turns',), ()),
        ('GET', '/formats'): ('versions', (), ()),
        ('GET', '/format'): ('format_version', ('version',), ()),
        ('GET', '/standard-format'): ('standard', (), ()),
        ('POST', '/meets'): ('open', ('meet_id', 'version'), ()),
        ('GET', '/meet'): ('meet', ('meet_id',), ()),
        ('POST', '/turns/start'): ('start', (*TURN, 'at'), ()),
        ('POST', '/clock'): ('advance', (*TURN, 'at'), ()),
        ('GET', '/display'): ('display', TURN, ()),
        ('GET', '/bells'): ('bells', ('meet_id',), ('after', 'consumer_id')),
        ('POST', '/bells/ack'): ('acknowledge', ('meet_id', 'consumer_id', 'position'), ()),
        ('POST', '/meets/close'): ('close_meet_request', ('meet_id',), ()),
        ('POST', '/bell-pairs'): ('register_pair', ('pair_id', 'left_meet_id', 'right_meet_id'), ()),
        ('GET', '/bell-pairs'): ('read_bell_pairs', (), ('pair_id',)),
        ('GET', '/internal/turn'): ('turn_facts', TURN, ()),
        ('POST', '/internal/admissions'): ('admit', APPEAL, ()),
        ('POST', '/internal/rulings'): ('rule', (*APPEAL, 'kind', 'at'), ('seconds',)),
    }

    def publish(self, turns):
        with self.server.database.transaction(write=True) as connection:
            return 201, publish_format(FormatRepository(connection), turns)

    def versions(self):
        with self.server.database.transaction() as connection:
            return 200, {'versions': FormatRepository(connection).list_versions()}

    def format_version(self, version):
        with self.server.database.transaction() as connection:
            plan = FormatRepository(connection).get_version(version)
            if plan is None:
                raise Problem(404, 'unknown_format')
            return 200, {'version': version, 'turns': plan.to_payload()}

    def standard(self):
        with self.server.database.transaction() as connection:
            formats = FormatRepository(connection)
            version = formats.standard_version()
            return 200, {'version': version, 'turns': formats.get_version(version).to_payload()}

    def open(self, meet_id, version):
        with self.server.database.transaction(write=True) as connection:
            meet = open_meet(FormatRepository(connection), FloorRepository(connection), meet_id, version)
            return 201, meet.to_payload()

    def meet(self, meet_id):
        with self.server.database.transaction() as connection:
            return 200, FloorRepository(connection).require_meet(meet_id).to_payload()

    def start(self, meet_id, turn_id, at):
        with self.server.database.transaction(write=True) as connection:
            floor, clocks = FloorRepository(connection), ClockRepository(connection)
            start_turn(floor, clocks, meet_id, turn_id, at)
            return 201, read_display(floor, clocks, meet_id, turn_id)

    def advance(self, meet_id, turn_id, at):
        with self.server.database.transaction(write=True) as connection:
            floor, clocks = FloorRepository(connection), ClockRepository(connection)
            advance_clock(floor, clocks, meet_id, turn_id, at)
            return 200, read_display(floor, clocks, meet_id, turn_id)

    def display(self, meet_id, turn_id):
        with self.server.database.transaction() as connection:
            return 200, read_display(FloorRepository(connection), ClockRepository(connection), meet_id, turn_id)

    def bells(self, meet_id, after=None, consumer_id=None):
        with self.server.database.transaction() as connection:
            FloorRepository(connection).require_meet(meet_id)
            return 200, read_bell(ClockRepository(connection), ConsumerStore(connection), meet_id, after, consumer_id)

    def acknowledge(self, meet_id, consumer_id, position):
        with self.server.database.transaction(write=True) as connection:
            FloorRepository(connection).require_meet(meet_id)
            return 200, ack_bell(ClockRepository(connection), ConsumerStore(connection), meet_id, consumer_id, position)

    def close_meet_request(self, meet_id):
        with self.server.database.transaction(write=True) as connection:
            return 200, close_meet(FloorRepository(connection), ClockRepository(connection), meet_id)

    def register_pair(self, pair_id, left_meet_id, right_meet_id):
        with self.server.database.transaction(write=True) as connection:
            return register_bell_pair(
                FloorRepository(connection), BellPairRepository(connection),
                pair_id, left_meet_id, right_meet_id,
            )

    def read_bell_pairs(self, pair_id=None):
        with self.server.database.transaction() as connection:
            pairs = BellPairRepository(connection)
            if pair_id is None:
                return 200, {'pairs': [record.to_payload() for record in pairs.list_pairs()]}
            record = pairs.get_pair(pair_id)
            if record is None:
                raise Problem(404, 'unknown_pair', f'Unknown bell pair {pair_id!r}')
            return 200, record.to_payload()

    def turn_facts(self, meet_id, turn_id):
        with self.server.database.transaction() as connection:
            floor, clocks = FloorRepository(connection), ClockRepository(connection)
            display = read_display(floor, clocks, meet_id, turn_id)
            clock = clocks.get_turn(meet_id, turn_id)
            return 200, {
                'meet_id': meet_id,
                'turn_id': turn_id,
                'phase': display['phase'],
                'current': floor.require_meet(meet_id).current_turn == turn_id,
                'appeal_id': clock.appeal_id if clock else None,
            }

    def admit(self, meet_id, turn_id, appeal_id):
        with self.server.database.transaction(write=True) as connection:
            receipt = register_admitted_appeal(ClockRepository(connection), meet_id, turn_id, appeal_id)
            return 200, receipt

    def rule(self, meet_id, turn_id, appeal_id, kind, at, **amount):
        seconds = validate_ruling(kind, **amount)
        with self.server.database.transaction(write=True) as connection:
            receipt = apply_ruling(ClockRepository(connection), meet_id, turn_id, appeal_id, kind, seconds, at)
            return 200, asdict(receipt)


def create_floor_server(db_path, port=0):
    database = Database(db_path)
    with database.transaction(write=True) as connection:
        formats = FormatRepository(connection)
        formats.initialize_schema()
        FloorRepository(connection).initialize_schema()
        ClockRepository(connection).initialize_schema()
        ConsumerStore(connection).initialize_schema()
        BellPairRepository(connection).initialize_schema()
        initialize_standard_format(formats)
    server = ThreadingHTTPServer(('127.0.0.1', port), FloorRequestHandler)
    server.database = database
    return server


def main():
    parser = argparse.ArgumentParser(description='Debate floor, speaking clock and formal bell service')
    parser.add_argument('--db', required=True)
    parser.add_argument('--port', type=int, default=8041)
    arguments = parser.parse_args()
    with create_floor_server(arguments.db, arguments.port) as server:
        print(f'Floor listening on http://127.0.0.1:{server.server_port}', flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == '__main__':
    main()
