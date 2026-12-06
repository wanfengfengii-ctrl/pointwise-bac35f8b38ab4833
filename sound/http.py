import argparse
from http.server import ThreadingHTTPServer

from service import Database, JsonHandler, Problem
from sound.client import FloorBellClient, SoundHandoffUnavailable
from sound.repository import SoundRepository
from sound.ringing import complete_ring, resolve_ring_facts


class SoundRequestHandler(JsonHandler):
    text_fields = JsonHandler.text_fields | {
        'pair_id', 'left_meet_id', 'right_meet_id', 'request_id',
    }
    routes = {
        ('POST', '/ring'): ('ring', ('pair_id', 'meet_id', 'position', 'request_id'), ()),
        ('GET', '/ring'): ('ring_lookup', ('request_id',), ()),
        # The pair registry is authoritative on the floor; exposing the same
        # endpoint here forwards the registration over the HTTP handoff so
        # either service base URL can host the trial registration call.
        ('POST', '/bell-pairs'): (
            'register_pair_proxy',
            ('pair_id', 'left_meet_id', 'right_meet_id'), (),
        ),
        ('GET', '/bell-pairs'): ('read_pairs_proxy', (), ('pair_id',)),
    }

    def ring(self, pair_id, meet_id, position, request_id):
        if type(position) is not int or position < 1:
            raise Problem(400, 'invalid_field', 'position must be a positive integer')

        database = self.server.database

        # Fast path and binding check for an already accepted request id.
        with database.transaction() as connection:
            repository = SoundRepository(connection)
            existing = repository.get_request(request_id)
            if existing is not None:
                if (existing.pair_id, existing.meet_id, existing.position) != (
                    pair_id, meet_id, position
                ):
                    raise Problem(
                        409, 'request_identity_conflict',
                        'request_id is bound to different original parameters',
                    )
                if existing.status == 'succeeded' and existing.ring_id is not None:
                    return 200, repository.receipt(existing.ring_id)

        try:
            target, sibling = resolve_ring_facts(
                self.server.floor_client, pair_id, meet_id, position
            )
        except SoundHandoffUnavailable:
            # Ordering/handoff is not resolvable right now: accept and bind
            # the request, persist no successful receipt, answer 202.  A
            # later same-id/same-params call continues or reclaims it.
            with database.transaction(write=True) as connection:
                SoundRepository(connection).insert_pending(
                    request_id, pair_id, meet_id, position
                )
            return 202, {'request_id': request_id, 'status': 'pending'}

        with database.transaction(write=True) as connection:
            receipt = complete_ring(
                connection, request_id, pair_id, meet_id, position, target, sibling
            )
        return 200, receipt

    def ring_lookup(self, request_id):
        with self.server.database.transaction() as connection:
            repository = SoundRepository(connection)
            record = repository.get_request(request_id)
            if record is None:
                raise Problem(404, 'unknown_request', f'Unknown ring request {request_id!r}')
            if record.status == 'succeeded' and record.ring_id is not None:
                return 200, repository.receipt(record.ring_id)
            return 202, {'request_id': request_id, 'status': 'pending'}

    def register_pair_proxy(self, pair_id, left_meet_id, right_meet_id):
        try:
            payload = self.server.floor_client.register_pair(
                pair_id, left_meet_id, right_meet_id
            )
        except SoundHandoffUnavailable as error:
            raise Problem(503, 'floor_unavailable', str(error)) from error
        return 201, payload

    def read_pairs_proxy(self, pair_id=None):
        try:
            if pair_id is None:
                return 200, self.server.floor_client.list_pairs()
            return 200, self.server.floor_client.get_pair(pair_id)
        except SoundHandoffUnavailable as error:
            raise Problem(503, 'floor_unavailable', str(error)) from error


def create_sound_server(db_path, floor_url, port=0, timeout=10):
    database = Database(db_path)
    with database.transaction(write=True) as connection:
        SoundRepository(connection).initialize_schema()
    server = ThreadingHTTPServer(('127.0.0.1', port), SoundRequestHandler)
    server.database = database
    server.floor_client = FloorBellClient(floor_url, timeout=timeout)
    return server


# Descriptive aliases for service-factory callers and alternative imports.
create_ring_server = create_sound_server
create_bell_pair_server = create_sound_server


def main():
    parser = argparse.ArgumentParser(description='Shared two-hall bell amplifier service')
    parser.add_argument('--db', required=True)
    parser.add_argument('--port', type=int, default=8043)
    parser.add_argument('--floor-url', default='http://127.0.0.1:8041')
    parser.add_argument('--timeout', type=float, default=10)
    arguments = parser.parse_args()
    with create_sound_server(
        arguments.db, arguments.floor_url, arguments.port, arguments.timeout
    ) as server:
        print(f'Sound listening on http://127.0.0.1:{server.server_port}', flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == '__main__':
    main()
