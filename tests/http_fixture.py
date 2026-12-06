import json
import unittest
from contextlib import ExitStack, contextmanager
from dataclasses import dataclass, field
from http.server import ThreadingHTTPServer
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event, Thread
from urllib.error import HTTPError
from urllib.parse import urlencode, urlsplit
from urllib.request import ProxyHandler, Request, build_opener

from floor.http import create_floor_server
from judging.http import create_judging_server
from service import JsonHandler


SAMPLES = Path(__file__).resolve().parents[1] / 'samples'


def request_json(url, method, path, body=None):
    data = json.dumps(body).encode('utf-8') if body is not None else None
    request = Request(url + path, data=data, method=method, headers={'Content-Type': 'application/json'})
    opener = build_opener(ProxyHandler({}))
    try:
        with opener.open(request, timeout=15) as response:
            return response.status, json.load(response)
    except HTTPError as error:
        with error:
            return error.code, json.load(error)


@dataclass
class RequestGate:
    path: str
    after_forwarding: bool
    reached: Event = field(default_factory=Event)
    release: Event = field(default_factory=Event)

    def hold(self):
        self.reached.set()
        return self.release.wait(timeout=10)


class RelayHandler(JsonHandler):
    def handle_request(self):
        path = urlsplit(self.path).path
        body = self.read_arguments('') if self.command == 'POST' else None
        gate = self.server.gate
        gate = gate if gate is not None and gate.path == path else None
        if gate and not gate.after_forwarding and not gate.hold():
            self.write_json(503, {'error': 'relay_timeout'})
            return
        status, result = request_json(self.server.target, self.command, self.path, body)
        if gate and gate.after_forwarding and not gate.hold():
            self.write_json(503, {'error': 'relay_timeout'})
            return
        if status == 200 and self.server.drop_ack == path:
            self.server.drop_ack = None
            self.close_connection = True
            return
        self.write_json(status, result)


def server_url(server):
    return f'http://127.0.0.1:{server.server_port}'


@contextmanager
def running(server):
    with server:
        worker = Thread(target=server.serve_forever, kwargs={'poll_interval': 0.02}, daemon=True)
        worker.start()
        try:
            yield server
        finally:
            server.shutdown()
            worker.join()


class Rig:
    def __enter__(self):
        self.resources = ExitStack()
        self.directory = Path(self.resources.enter_context(TemporaryDirectory()))
        self.services = self.resources.enter_context(ExitStack())
        try:
            self.restart()
        except BaseException:
            self.resources.close()
            raise
        return self

    def __exit__(self, *exception):
        return self.resources.__exit__(*exception)

    def restart(self):
        self.services.close()
        self.floor = self.services.enter_context(running(create_floor_server(self.directory / 'floor.sqlite3')))
        relay = ThreadingHTTPServer(('127.0.0.1', 0), RelayHandler)
        relay.target = server_url(self.floor)
        relay.gate = None
        relay.drop_ack = None
        self.relay = self.services.enter_context(running(relay))
        self.judge = self.services.enter_context(running(create_judging_server(
            self.directory / 'judging.sqlite3', server_url(self.relay), timeout=12,
        )))

    def request(self, target, method, path, body=None):
        server = {'floor': self.floor, 'judge': self.judge}[target]
        return request_json(server_url(server), method, path, body)

    def expect(self, status, target, method, path, body=None):
        actual, result = self.request(target, method, path, body)
        if actual != status:
            raise AssertionError(f'{target} {method} {path}: expected {status}, got {actual}: {result}')
        return result

    def publish(self, turns):
        return self.expect(201, 'floor', 'POST', '/formats', {'turns': turns})

    def standard(self):
        return self.expect(200, 'floor', 'GET', '/standard-format')

    def open(self, meet='A', version=None):
        if version is None:
            version = self.standard()['version']
        return self.expect(201, 'floor', 'POST', '/meets', {'meet_id': meet, 'version': version})

    def start(self, at=0, meet='A', turn='R1'):
        return self.expect(201, 'floor', 'POST', '/turns/start', {**turn_key(meet, turn), 'at': at})

    def advance(self, at, meet='A', turn='R1'):
        return self.expect(200, 'floor', 'POST', '/clock', {**turn_key(meet, turn), 'at': at})

    def display(self, meet='A', turn='R1'):
        return self.expect(200, 'floor', 'GET', '/display?' + urlencode(turn_key(meet, turn)))

    def bells(self, meet='A', **position):
        query = urlencode({'meet_id': meet, **position})
        return self.expect(200, 'floor', 'GET', '/bells?' + query)['events']

    def ack(self, consumer, position, meet='A'):
        body = {'meet_id': meet, 'consumer_id': consumer, 'position': position}
        return self.expect(200, 'floor', 'POST', '/bells/ack', body)['position']

    def appeal(self, status=200, **changes):
        return self.expect(status, 'judge', 'POST', '/appeals', {**appeal_key(), 'reason': '麦克风掉线', **changes})

    def read_appeal(self):
        return self.expect(200, 'judge', 'GET', '/appeal?' + urlencode(appeal_key()))

    def ruling(self, kind, **amount):
        return self.expect(200, 'judge', 'POST', '/rulings', {**appeal_key(), 'kind': kind, **amount})

    def deliver(self, at, status=200):
        return self.expect(status, 'judge', 'POST', '/deliveries', {**appeal_key(), 'at': at})


def turn_key(meet='A', turn='R1'):
    return {'meet_id': meet, 'turn_id': turn}


def appeal_key():
    return {**turn_key(), 'appeal_id': 'A1'}


class ServiceTestCase(unittest.TestCase):
    def setUp(self):
        self.rig = self.enterContext(Rig())


def run_demo(*, emit):
    steps = json.loads((SAMPLES / 'requests.json').read_text(encoding='utf-8'))
    format_body = json.loads((SAMPLES / 'format.json').read_text(encoding='utf-8'))
    responses = {}
    with Rig() as rig:
        for step in steps:
            body = format_body if step.get('body_file') == 'format.json' else step.get('body')
            responses[step['name']] = rig.expect(step['status'], step['target'], step['method'], step['path'], body)

    actual = {}
    for name in ('start', 'pause', 'resume', 'finish'):
        display = responses[name]
        actual[name] = [display['phase'], display['remaining_seconds'], display['spoken_seconds']]
    expected = {
        'start': ['speaking', 8, 0], 'pause': ['paused', 0, 8],
        'resume': ['speaking', 3, 8], 'finish': ['finished', 0, 11],
    }
    first_bells = responses['first_bells']['events']
    later_bells = responses['next_bells']['events']
    downstream = {
        'paused_bells': responses['paused_bells']['events'],
        'first_bells': [[event['turn_id'], event['finished_at'], event['spoken_seconds']] for event in first_bells],
        'cursor': responses['ack']['position'],
        'next_bells': [event['turn_id'] for event in later_bells],
        'closeout': [[turn['turn_id'], turn['spoken_seconds'], turn['granted_seconds']]
                     for turn in responses['close']['turns']],
    }
    downstream_expected = {
        'paused_bells': [], 'first_bells': [['R1', 16, 11]], 'cursor': 1,
        'next_bells': ['R2'], 'closeout': [['R1', 11, 3], ['R2', 6, 0]],
    }
    if (actual, downstream) != (expected, downstream_expected):
        raise AssertionError(f'Expected {(expected, downstream_expected)}, observed {(actual, downstream)}')
    if not responses['deliver']['ruling_delivered']:
        raise AssertionError('The judging desk did not confirm the delivered ruling')
    if emit:
        evidence = {
            'case_id': 'v4',
            'input': {'plan': format_body, 'opened_at': 0, 'nominal_limit': 8, 'delivered_at': 13, 'granted_seconds': 3},
            'expected': expected,
            'actual': actual,
            'downstream_expected': downstream_expected,
            'downstream_actual': downstream,
            'code_paths': ['clock/elapsed.py', 'clock/appeal_effects.py', 'clock/terminal.py',
                           'judging/delivery.py', 'presentation/bell_feed.py', 'floor/closeout.py'],
            'oracle': '手算发言区间为 [0,8) 和 [13,16)，中间五秒不计时。次轮 [16,22) 为六秒。按固定场序逐轮核对铃与摘要。',
        }
        print('POINTWISE_SCENARIO ' + json.dumps(evidence, ensure_ascii=False))
    return responses


if __name__ == '__main__':
    run_demo(emit=True)
