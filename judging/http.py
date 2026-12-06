import argparse
from http.server import ThreadingHTTPServer

from judging.decisions import decide_appeal
from judging.delivery import LectureClient, deliver_admission, retry_pending_deliveries
from judging.intake import file_appeal
from judging.repository import JudgingRepository
from service import Database, JsonHandler, Problem


APPEAL = ('meet_id', 'turn_id', 'appeal_id')


def admission_result(record):
    if record.status == 'rejected':
        raise Problem(record.rejection_status, record.rejection_code)
    return (202 if record.status == 'pending' else 200), record.to_payload()


class JudgingRequestHandler(JsonHandler):
    routes = {
        ('POST', '/appeals'): ('file', (*APPEAL, 'reason'), ()),
        ('GET', '/appeal'): ('read_appeal', APPEAL, ()),
        ('POST', '/rulings'): ('decide', (*APPEAL, 'kind'), ('seconds',)),
        ('POST', '/deliveries'): ('deliver', (*APPEAL, 'at'), ()),
    }

    def file(self, meet_id, turn_id, appeal_id, reason):
        database = self.server.database
        with database.transaction(write=True) as connection:
            record = file_appeal(JudgingRepository(connection), meet_id, turn_id, appeal_id, reason)
        outcome = deliver_admission(database, self.server.lecture, record)
        return admission_result(outcome)

    def read_appeal(self, meet_id, turn_id, appeal_id):
        with self.server.database.transaction() as connection:
            record = JudgingRepository(connection).require_appeal(meet_id, turn_id, appeal_id)
            return 200, record.to_payload()

    def decide(self, meet_id, turn_id, appeal_id, kind, **amount):
        with self.server.database.transaction(write=True) as connection:
            record = decide_appeal(JudgingRepository(connection), meet_id, turn_id, appeal_id, kind, **amount)
            return 200, record.to_payload()

    def deliver(self, meet_id, turn_id, appeal_id, at):
        record = retry_pending_deliveries(
            self.server.database, self.server.lecture, meet_id, turn_id, appeal_id, at
        )
        status, payload = admission_result(record)
        if record.ruling_kind is not None and not record.ruling_delivered:
            status = 202
        return status, payload


def create_judging_server(db_path, floor_url, port=0, timeout=5):
    database = Database(db_path)
    with database.transaction(write=True) as connection:
        JudgingRepository(connection).initialize_schema()
    server = ThreadingHTTPServer(('127.0.0.1', port), JudgingRequestHandler)
    server.database = database
    server.lecture = LectureClient(floor_url, timeout)
    return server


def main():
    parser = argparse.ArgumentParser(description='Debate equipment appeal and ruling service')
    parser.add_argument('--db', required=True)
    parser.add_argument('--floor-url', default='http://127.0.0.1:8041')
    parser.add_argument('--port', type=int, default=8042)
    arguments = parser.parse_args()
    with create_judging_server(arguments.db, arguments.floor_url, arguments.port) as server:
        print(f'Judging listening on http://127.0.0.1:{server.server_port}', flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == '__main__':
    main()
