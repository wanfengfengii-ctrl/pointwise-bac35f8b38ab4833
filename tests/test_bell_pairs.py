"""Regression tests for the two-hall shared sound amplifier trial interface.

Covers BELL_PAIRS.md: pair registration rules, the coalesce/separate ringing
rules, appeal-denial finalization ordering, idempotent receipts across
request ids and restarts, 202 pending recovery, lost acknowledgements,
HTTP handoff gates and the error status matrix.
"""
import re
import sqlite3
import subprocess
import sys
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack, contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.error import URLError
from urllib.parse import urlencode

from floor.http import create_floor_server
from judging.http import create_judging_server
from sound.http import create_sound_server
from tests.bell_pair_fixture import expect, relay_to, service_process
from tests.http_fixture import RequestGate, request_json, running, server_url

ROOT = Path(__file__).resolve().parents[1]


def query(path, **params):
    return path + '?' + urlencode(params)


def standard_version(url):
    return expect(url, 'GET', '/standard-format')['version']


def create_meet(url, meet_id, version, status=201):
    return expect(url, 'POST', '/meets', status, {'meet_id': meet_id, 'version': version})


def start_turn(url, meet_id, at=0, turn_id='R1', status=201):
    return expect(url, 'POST', '/turns/start', status,
                  {'meet_id': meet_id, 'turn_id': turn_id, 'at': at})


def advance(url, meet_id, at, turn_id='R1', status=200):
    return expect(url, 'POST', '/clock', status,
                  {'meet_id': meet_id, 'turn_id': turn_id, 'at': at})


def read_bells(url, meet_id):
    return expect(url, 'GET', query('/bells', meet_id=meet_id))['events']


def register_pair(url, body, status=201):
    return expect(url, 'POST', '/bell-pairs', status, body)


def ring(url, body, status=200):
    return expect(url, 'POST', '/ring', status, body)


def read_ring(url, request_id, status=200):
    return expect(url, 'GET', query('/ring', request_id=request_id), status)


def pair_body(pair='AB', left='A', right='B'):
    return {'pair_id': pair, 'left_meet_id': left, 'right_meet_id': right}


@contextmanager
def pair_system(*, floor_via_relay=False, sound_via_relay=False, judge=False):
    """In-process floor (+ optional judge) and sound services with temp DBs."""
    with TemporaryDirectory() as directory:
        work = Path(directory)
        stack = ExitStack()
        try:
            floor = stack.enter_context(running(create_floor_server(work / 'floor.sqlite3')))
            floor_url = server_url(floor)
            floor_relay = None
            floor_front = floor_url
            if floor_via_relay:
                floor_relay = stack.enter_context(relay_to(floor_url))
                floor_front = server_url(floor_relay)

            judge_server = None
            judge_url = None
            if judge:
                judge_server = stack.enter_context(
                    running(create_judging_server(work / 'judge.sqlite3', floor_front))
                )
                judge_url = server_url(judge_server)

            sound_relay = None
            sound_front_floor = floor_front
            if sound_via_relay:
                sound_relay = stack.enter_context(relay_to(floor_front))
                sound_front_floor = server_url(sound_relay)

            sound = stack.enter_context(
                running(create_sound_server(work / 'sound.sqlite3', sound_front_floor))
            )
            sound_url = server_url(sound)
            yield type('System', (), {
                'work': work,
                'floor_url': floor_url,
                'floor_front_url': floor_front,
                'floor_relay': floor_relay,
                'judge_url': judge_url,
                'sound_url': sound_url,
                'sound_relay': sound_relay,
                'sound_db': work / 'sound.sqlite3',
            })()
        finally:
            stack.close()


def prepare_ab(system, *, start=True, pair='AB', left='A', right='B'):
    """Create A/B, register the pair and optionally open both first turns."""
    version = standard_version(system.floor_url)
    create_meet(system.floor_url, left, version)
    create_meet(system.floor_url, right, version)
    pair_payload = register_pair(system.floor_url, pair_body(pair, left, right))
    if start:
        start_turn(system.floor_url, left, 0)
        start_turn(system.floor_url, right, 0)
    return version, pair_payload


def deny_bell_via_judge(judge_url, floor_url, meet='B', appeal_id='B1', at=8):
    """Register a device appeal, pause at the limit, deny and deliver at `at`."""
    body = {'meet_id': meet, 'turn_id': 'R1', 'appeal_id': appeal_id, 'reason': '麦克风掉线'}
    identity = {'meet_id': meet, 'turn_id': 'R1', 'appeal_id': appeal_id}
    appeal = expect(judge_url, 'POST', '/appeals', 200, body)
    self_assert = None
    paused = advance(floor_url, meet, at)
    assert paused['phase'] == 'paused', paused
    assert read_bells(floor_url, meet) == []
    ruling = expect(judge_url, 'POST', '/rulings', 200,
                    {**identity, 'kind': 'deny'})
    assert ruling['ruling'] == {'kind': 'deny', 'seconds': 0}
    delivered = expect(judge_url, 'POST', '/deliveries', 200,
                       {**identity, 'at': at})
    assert delivered['ruling_delivered'] is True, delivered
    bells = read_bells(floor_url, meet)
    assert len(bells) == 1 and bells[0]['finished_at'] == at, bells
    return bells[0]


class PairRegistrationTests(unittest.TestCase):
    def test_registration_rules_idempotency_and_error_matrix(self):
        system = self.enterContext(pair_system())
        floor, sound = system.floor_url, system.sound_url
        version = standard_version(floor)
        create_meet(floor, 'A', version)
        create_meet(floor, 'B', version)

        registered = register_pair(floor, pair_body())
        self.assertEqual(registered, {
            'pair_id': 'AB', 'left_meet_id': 'A', 'right_meet_id': 'B',
            'left_turn_id': 'R1', 'right_turn_id': 'R1',
        })
        # Original id + original members replay the identical result.
        self.assertEqual(register_pair(floor, pair_body()), registered)
        self.assertEqual(
            expect(floor, 'GET', query('/bell-pairs', pair_id='AB'), 200), registered)
        self.assertEqual(expect(floor, 'GET', '/bell-pairs', 200)['pairs'], [registered])
        expect(floor, 'GET', query('/bell-pairs', pair_id='NOPE'), 404)

        # Swapping sides under the same pair id is a parameter change.
        conflict = register_pair(floor, pair_body(left='B', right='A'), 409)
        self.assertEqual(conflict['error'], 'pair_identity_conflict')
        # Same id with a different member set is also a parameter change.
        create_meet(floor, 'C', version)
        register_pair(floor, pair_body(pair='AB', left='A', right='C'), 409)
        # A meet cannot join a second group.
        register_pair(floor, pair_body(pair='AC', left='A', right='C'), 409)
        # Distinct members required.
        register_pair(floor, pair_body(pair='EQ', left='A', right='A'), 409)
        # Unknown meet -> 404.
        register_pair(floor, pair_body(pair='UZ', left='A', right='Z'), 404)
        # Field / shape errors -> 400.
        expect(floor, 'POST', '/bell-pairs', 400, {'pair_id': 'X', 'left_meet_id': 'A'})
        expect(floor, 'POST', '/bell-pairs', 400,
               {'pair_id': '', 'left_meet_id': 'A', 'right_meet_id': 'B'})
        expect(floor, 'POST', '/bell-pairs', 400,
               {'pair_id': 'X', 'left_meet_id': 'A', 'right_meet_id': 'B', 'extra': 1})

        # Replay still works after the pair's meets have opened their rounds.
        start_turn(floor, 'A', 0)
        start_turn(floor, 'B', 0)
        self.assertEqual(register_pair(floor, pair_body()), registered)

        # A fresh pair may be registered while its own meets are unopened.
        create_meet(floor, 'D', version)
        create_meet(floor, 'E', version)
        cd = register_pair(floor, pair_body(pair='CD', left='C', right='D'))
        self.assertEqual((cd['left_turn_id'], cd['right_turn_id']), ('R1', 'R1'))
        # First registration after a round has opened is refused.
        start_turn(floor, 'E', 0)
        register_pair(floor, pair_body(pair='EF', left='E', right='D'), 409)

        # The sound service exposes the same registration endpoint via the
        # HTTP handoff (and its read view agrees).
        create_meet(floor, 'G', version)
        create_meet(floor, 'H', version)
        gh = register_pair(sound, pair_body(pair='GH', left='G', right='H'))
        self.assertEqual(gh, {
            'pair_id': 'GH', 'left_meet_id': 'G', 'right_meet_id': 'H',
            'left_turn_id': 'R1', 'right_turn_id': 'R1',
        })
        self.assertEqual(
            expect(sound, 'GET', query('/bell-pairs', pair_id='GH'), 200), gh)


class CoalesceAndSeparateTests(unittest.TestCase):
    def test_equal_seconds_coalesce_into_one_receipt_with_two_bells(self):
        system = self.enterContext(pair_system())
        floor, sound = system.floor_url, system.sound_url
        prepare_ab(system)
        advance(floor, 'A', 8)
        advance(floor, 'B', 8)
        pos_a = read_bells(floor, 'A')[0]['position']
        pos_b = read_bells(floor, 'B')[0]['position']

        receipt = ring(sound, {'pair_id': 'AB', 'meet_id': 'A', 'position': pos_a,
                               'request_id': 'req-A'})
        self.assertEqual(receipt, {
            'ring_id': 'ring-1', 'finished_at': 8,
            'bells': [
                {'meet_id': 'A', 'turn_id': 'R1', 'position': pos_a},
                {'meet_id': 'B', 'turn_id': 'R1', 'position': pos_b},
            ],
        })
        # The other hall reclaims the same original receipt with its own number.
        reclaimed = ring(sound, {'pair_id': 'AB', 'meet_id': 'B', 'position': pos_b,
                                 'request_id': 'req-B'})
        self.assertEqual(reclaimed, receipt)
        # A fresh request id for an already covered bell returns the same ring.
        self.assertEqual(
            ring(sound, {'pair_id': 'AB', 'meet_id': 'A', 'position': pos_a,
                         'request_id': 'req-A-again'}),
            receipt,
        )
        # Queries are read-only and return the original receipt.
        self.assertEqual(read_ring(sound, 'req-A'), receipt)
        self.assertEqual(read_ring(sound, 'req-B'), receipt)
        expect(sound, 'GET', query('/ring', request_id='unknown'), 404)

        with sqlite3.connect(system.sound_db) as db:
            self.assertEqual(db.execute('SELECT COUNT(*) FROM rings').fetchone()[0], 1)
            self.assertEqual(db.execute('SELECT COUNT(*) FROM ring_bells').fetchone()[0], 2)
            covered = {row[0] for row in db.execute('SELECT position FROM ring_bells')}
            self.assertEqual(covered, {pos_a, pos_b})

    def test_ring_before_sibling_finishes_separates_even_at_same_second(self):
        system = self.enterContext(pair_system())
        floor, sound = system.floor_url, system.sound_url
        prepare_ab(system)
        advance(floor, 'A', 8)
        pos_a = read_bells(floor, 'A')[0]['position']

        first = ring(sound, {'pair_id': 'AB', 'meet_id': 'A', 'position': pos_a,
                              'request_id': 'first-A'})
        self.assertEqual(first, {
            'ring_id': 'ring-1', 'finished_at': 8,
            'bells': [{'meet_id': 'A', 'turn_id': 'R1', 'position': pos_a}],
        })

        # B settles at the same wall second, but after the first actual sound.
        advance(floor, 'B', 8)
        pos_b = read_bells(floor, 'B')[0]['position']
        second = ring(sound, {'pair_id': 'AB', 'meet_id': 'B', 'position': pos_b,
                              'request_id': 'first-B'})
        self.assertEqual(second, {
            'ring_id': 'ring-2', 'finished_at': 8,
            'bells': [{'meet_id': 'B', 'turn_id': 'R1', 'position': pos_b}],
        })
        self.assertNotEqual(first['ring_id'], second['ring_id'])

        self.assertEqual(
            ring(sound, {'pair_id': 'AB', 'meet_id': 'A', 'position': pos_a,
                         'request_id': 'again-A'}), first)
        self.assertEqual(
            ring(sound, {'pair_id': 'AB', 'meet_id': 'B', 'position': pos_b,
                         'request_id': 'again-B'}), second)
        with sqlite3.connect(system.sound_db) as db:
            self.assertEqual(db.execute('SELECT COUNT(*) FROM rings').fetchone()[0], 2)
            self.assertEqual(db.execute('SELECT COUNT(*) FROM ring_bells').fetchone()[0], 2)

    def test_different_finish_seconds_always_ring_separately(self):
        system = self.enterContext(pair_system())
        floor, sound = system.floor_url, system.sound_url
        prepare_ab(system)
        advance(floor, 'A', 8)
        advance(floor, 'B', 9)
        pos_a = read_bells(floor, 'A')[0]['position']
        pos_b = read_bells(floor, 'B')[0]['position']

        receipt_a = ring(sound, {'pair_id': 'AB', 'meet_id': 'A', 'position': pos_a,
                                  'request_id': 'ra'})
        receipt_b = ring(sound, {'pair_id': 'AB', 'meet_id': 'B', 'position': pos_b,
                                'request_id': 'rb'})
        self.assertEqual(receipt_a['finished_at'], 8)
        self.assertEqual(receipt_a['bells'],
                         [{'meet_id': 'A', 'turn_id': 'R1', 'position': pos_a}])
        self.assertEqual(receipt_b['finished_at'], 9)
        self.assertEqual(receipt_b['bells'],
                         [{'meet_id': 'B', 'turn_id': 'R1', 'position': pos_b}])
        self.assertNotEqual(receipt_a['ring_id'], receipt_b['ring_id'])

    def test_finished_hall_can_ring_alone_while_pair_sibling_unopened(self):
        system = self.enterContext(pair_system())
        floor, sound = system.floor_url, system.sound_url
        version = standard_version(floor)
        create_meet(floor, 'A', version)
        create_meet(floor, 'B', version)
        register_pair(floor, pair_body())  # both merely created, neither opened
        start_turn(floor, 'A', 0)
        advance(floor, 'A', 8)
        pos_a = read_bells(floor, 'A')[0]['position']
        solo = ring(sound, {'pair_id': 'AB', 'meet_id': 'A', 'position': pos_a,
                            'request_id': 'solo'})
        self.assertEqual(solo['bells'],
                         [{'meet_id': 'A', 'turn_id': 'R1', 'position': pos_a}])
        self.assertEqual(read_ring(sound, 'solo'), solo)

    def test_multiple_pairs_keep_independent_ring_sequences(self):
        system = self.enterContext(pair_system())
        floor, sound = system.floor_url, system.sound_url
        prepare_ab(system)
        prepare_ab(system, pair='CD', left='C', right='D')
        advance(floor, 'A', 8)
        advance(floor, 'B', 8)
        advance(floor, 'C', 8)
        advance(floor, 'D', 8)
        a = read_bells(floor, 'A')[0]['position']
        c = read_bells(floor, 'C')[0]['position']
        r_ab = ring(sound, {'pair_id': 'AB', 'meet_id': 'A', 'position': a,
                            'request_id': 'rab'})
        r_cd = ring(sound, {'pair_id': 'CD', 'meet_id': 'C', 'position': c,
                            'request_id': 'rcd'})
        self.assertEqual(r_ab['ring_id'], 'ring-1')
        self.assertEqual(r_cd['ring_id'], 'ring-2')
        self.assertEqual(len(r_ab['bells']), 2)
        self.assertEqual(len(r_cd['bells']), 2)


class AppealOrderingTests(unittest.TestCase):
    def test_denial_finalization_before_first_sound_coalesces(self):
        system = self.enterContext(pair_system(judge=True))
        floor, judge, sound = system.floor_url, system.judge_url, system.sound_url
        prepare_ab(system)
        advance(floor, 'A', 8)
        pos_a = read_bells(floor, 'A')[0]['position']
        bell_b = deny_bell_via_judge(judge, floor, at=8)
        self.assertEqual(bell_b['finished_at'], 8)

        receipt = ring(sound, {'pair_id': 'AB', 'meet_id': 'A', 'position': pos_a,
                               'request_id': 'appeal-coalesce'})
        self.assertEqual(receipt['finished_at'], 8)
        self.assertEqual([(b['meet_id'], b['position']) for b in receipt['bells']],
                         [('A', pos_a), ('B', bell_b['position'])])

    def test_denial_finalization_after_first_sound_rings_separately(self):
        system = self.enterContext(pair_system(judge=True))
        floor, judge, sound = system.floor_url, system.judge_url, system.sound_url
        prepare_ab(system)
        advance(floor, 'A', 8)
        pos_a = read_bells(floor, 'A')[0]['position']
        first = ring(sound, {'pair_id': 'AB', 'meet_id': 'A', 'position': pos_a,
                             'request_id': 'appeal-first'})
        self.assertEqual([b['meet_id'] for b in first['bells']], ['A'])

        bell_b = deny_bell_via_judge(judge, floor, at=8)
        second = ring(sound, {'pair_id': 'AB', 'meet_id': 'B',
                              'position': bell_b['position'], 'request_id': 'appeal-second'})
        self.assertEqual([b['meet_id'] for b in second['bells']], ['B'])
        self.assertNotEqual(first['ring_id'], second['ring_id'])
        self.assertEqual(second['finished_at'], 8)


class RingErrorTests(unittest.TestCase):
    def setUp(self):
        self.system = self.enterContext(pair_system())
        self.floor = self.system.floor_url
        self.sound = self.system.sound_url
        prepare_ab(self.system)
        advance(self.floor, 'A', 8)
        advance(self.floor, 'B', 8)
        self.pos_a = read_bells(self.floor, 'A')[0]['position']
        self.pos_b = read_bells(self.floor, 'B')[0]['position']

    def body(self, **overrides):
        body = {'pair_id': 'AB', 'meet_id': 'A', 'position': self.pos_a,
                'request_id': 'req-base'}
        body.update(overrides)
        return body

    def test_field_validation_returns_400(self):
        ring(self.sound, {'pair_id': 'AB', 'meet_id': 'A', 'position': 0,
                          'request_id': 'zero'}, 400)
        ring(self.sound, {'pair_id': 'AB', 'meet_id': 'A', 'position': -3,
                          'request_id': 'neg'}, 400)
        ring(self.sound, {'pair_id': 'AB', 'meet_id': 'A', 'position': '1',
                          'request_id': 'str'}, 400)
        ring(self.sound, {'pair_id': 'AB', 'meet_id': 'A', 'position': True,
                          'request_id': 'bool'}, 400)
        ring(self.sound, {'pair_id': '', 'meet_id': 'A', 'position': self.pos_a,
                          'request_id': 'empty'}, 400)
        expect(self.sound, 'POST', '/ring', 400,
               {'pair_id': 'AB', 'meet_id': 'A', 'position': self.pos_a})
        expect(self.sound, 'POST', '/ring', 400,
               {'pair_id': 'AB', 'meet_id': 'A', 'position': self.pos_a,
                'request_id': 'x', 'unexpected': 1})

    def test_unknown_references_return_404(self):
        ring(self.sound, self.body(request_id='unknown-pair', pair_id='ZZ'), 404)
        ring(self.sound, self.body(request_id='unknown-bell', position=9999), 404)
        expect(self.sound, 'GET', query('/ring', request_id='never-seen'), 404)

    def test_conflicts_return_409(self):
        # Same request id, different bound parameters.
        ring(self.sound, self.body(request_id='dup', position=self.pos_a), 200)
        changed = ring(self.sound, self.body(
            request_id='dup', meet_id='B', position=self.pos_b), 409)
        self.assertEqual(changed['error'], 'request_identity_conflict')
        # Same id and same parameters keeps reclaiming the original receipt.
        self.assertEqual(ring(self.sound, self.body(request_id='dup')),
                         read_ring(self.sound, 'dup'))

        # Using the other hall's existing bell number with the wrong meet.
        cross = ring(self.sound, self.body(
            request_id='cross', meet_id='A', position=self.pos_b), 409)
        self.assertEqual(cross['error'], 'bell_meet_conflict')

        # A meet that is not a member of the pair is a qualification conflict.
        version = standard_version(self.floor)
        create_meet(self.floor, 'C', version)
        ring(self.sound, self.body(request_id='outsider', meet_id='C'), 409)

    def test_non_first_turn_bell_is_rejected(self):
        start_turn(self.floor, 'A', 8, turn_id='R2')
        advance(self.floor, 'A', 14, turn_id='R2')
        a_bells = read_bells(self.floor, 'A')
        r2 = next(event for event in a_bells if event['turn_id'] == 'R2')
        rejected = ring(self.sound, self.body(
            request_id='r2-bell', position=r2['position']), 409)
        self.assertEqual(rejected['error'], 'non_trial_turn')
        # The first-turn bell still works.
        receipt = ring(self.sound, self.body(request_id='r1-ok'))
        self.assertEqual([b['position'] for b in receipt['bells']],
                         sorted([self.pos_a, self.pos_b]))


class PendingAndRecoveryTests(unittest.TestCase):
    def test_dropped_floor_answer_makes_request_pending_then_recovers(self):
        system = self.enterContext(pair_system(sound_via_relay=True))
        floor, sound, relay = system.floor_url, system.sound_url, system.sound_relay
        prepare_ab(system)
        advance(floor, 'A', 8)
        pos_a = read_bells(floor, 'A')[0]['position']

        # The sound's first floor handoff (pair lookup) gets its 200 reply
        # withheld once by the relay, simulating a lost success answer.
        relay.drop_ack = '/bell-pairs'
        pending = ring(sound, {'pair_id': 'AB', 'meet_id': 'A', 'position': pos_a,
                               'request_id': 'pending-1'}, 202)
        self.assertEqual(pending, {'request_id': 'pending-1', 'status': 'pending'})
        self.assertNotIn('ring_id', pending)
        self.assertEqual(read_ring(sound, 'pending-1', 202), pending)

        # The one-shot drop was consumed; same id + same params completes.
        receipt = ring(sound, {'pair_id': 'AB', 'meet_id': 'A', 'position': pos_a,
                               'request_id': 'pending-1'}, 200)
        self.assertEqual(receipt['ring_id'], 'ring-1')
        self.assertEqual([b['meet_id'] for b in receipt['bells']], ['A'])
        self.assertEqual(read_ring(sound, 'pending-1'), receipt)

        # B settles later and is therefore sounded separately.
        advance(floor, 'B', 8)
        pos_b = read_bells(floor, 'B')[0]['position']
        second = ring(sound, {'pair_id': 'AB', 'meet_id': 'B', 'position': pos_b,
                              'request_id': 'pending-2'}, 200)
        self.assertEqual([b['meet_id'] for b in second['bells']], ['B'])
        self.assertNotEqual(second['ring_id'], receipt['ring_id'])

    def test_gate_interleaving_coalesces_sibling_finish_during_read(self):
        with TemporaryDirectory() as directory:
            work = Path(directory)
            with running(create_floor_server(work / 'floor.sqlite3')) as floor_server:
                floor_url = server_url(floor_server)
                version = standard_version(floor_url)
                create_meet(floor_url, 'A', version)
                create_meet(floor_url, 'B', version)
                register_pair(floor_url, pair_body())
                start_turn(floor_url, 'A', 0)
                start_turn(floor_url, 'B', 0)
                advance(floor_url, 'A', 8)
                pos_a = read_bells(floor_url, 'A')[0]['position']

                with relay_to(floor_url) as relay:
                    gate = RequestGate('/bells', after_forwarding=False)
                    relay.gate = gate
                    with running(create_sound_server(
                            work / 'sound.sqlite3', server_url(relay))) as sound_server:
                        sound_url = server_url(sound_server)
                        body = {'pair_id': 'AB', 'meet_id': 'A', 'position': pos_a,
                                'request_id': 'gated-1'}
                        with ThreadPoolExecutor(max_workers=1) as workers:
                            future = workers.submit(
                                request_json, sound_url, 'POST', '/ring', body)
                            try:
                                self.assertTrue(gate.reached.wait(timeout=5),
                                                'gated bell read never reached relay')
                                # B settles in the window between the sound's
                                # bell-list fetch and its ring decision.
                                advance(floor_url, 'B', 8)
                                pos_b = read_bells(floor_url, 'B')[0]['position']
                            finally:
                                gate.release.set()
                            status, payload = future.result(timeout=15)
                        self.assertEqual(status, 200, payload)
                        self.assertEqual(payload['ring_id'], 'ring-1')
                        self.assertEqual(
                            [(b['meet_id'], b['position']) for b in payload['bells']],
                            [('A', pos_a), ('B', pos_b)],
                        )
                        self.assertEqual(read_ring(sound_url, 'gated-1'), payload)

    def test_lost_ring_response_reclaims_receipt_after_restart(self):
        with TemporaryDirectory() as directory:
            work = Path(directory)
            sound_db = work / 'sound.sqlite3'
            with running(create_floor_server(work / 'floor.sqlite3')) as floor_server:
                floor_url = server_url(floor_server)
                version = standard_version(floor_url)
                create_meet(floor_url, 'A', version)
                create_meet(floor_url, 'B', version)
                register_pair(floor_url, pair_body())
                start_turn(floor_url, 'A', 0)
                start_turn(floor_url, 'B', 0)
                advance(floor_url, 'A', 8)
                advance(floor_url, 'B', 8)
                pos_a = read_bells(floor_url, 'A')[0]['position']
                pos_b = read_bells(floor_url, 'B')[0]['position']
                body = {'pair_id': 'AB', 'meet_id': 'A', 'position': pos_a,
                        'request_id': 'lost-ack'}

                with service_process(create_sound_server, sound_db, floor_url) as sound_url:
                    # A relay in front of the sound withholds the one 200
                    # /ring reply after the sound has persisted the ring.
                    with relay_to(sound_url) as sound_relay:
                        sound_relay.drop_ack = '/ring'
                        try:
                            request_json(server_url(sound_relay), 'POST', '/ring', body)
                            self.fail('the dropped /ring response should break the client')
                        except (URLError, OSError):
                            pass

                    receipt = ring(sound_url, body, 200)
                    self.assertEqual(receipt['ring_id'], 'ring-1')
                    self.assertEqual(
                        [b['position'] for b in receipt['bells']], sorted([pos_a, pos_b]))
                    self.assertEqual(read_ring(sound_url, 'lost-ack'), receipt)

                # Reopen the same persistent sound database in a fresh process.
                with service_process(create_sound_server, sound_db, floor_url) as reopened:
                    self.assertEqual(read_ring(reopened, 'lost-ack'), receipt)
                    self.assertEqual(ring(reopened, body, 200), receipt)
                    b_body = {'pair_id': 'AB', 'meet_id': 'B', 'position': pos_b,
                              'request_id': 'lost-ack-b'}
                    self.assertEqual(ring(reopened, b_body, 200), receipt)


class CliEntryPointTests(unittest.TestCase):
    def test_module_cli_serves_on_ephemeral_port(self):
        with TemporaryDirectory() as directory:
            db = Path(directory) / 'cli-sound.sqlite3'
            process = subprocess.Popen(
                [sys.executable, '-B', '-m', 'sound.http',
                 '--db', str(db), '--port', '0',
                 '--floor-url', 'http://127.0.0.1:1'],
                stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, cwd=str(ROOT),
            )
            try:
                match = None
                for _ in range(10):
                    line = process.stdout.readline()
                    if not line:
                        break
                    match = re.search(r'http://127\.0\.0\.1:(\d+)', line)
                    if match:
                        break
                self.assertIsNotNone(match, 'sound CLI did not announce a listening port')
                url = f'http://127.0.0.1:{match.group(1)}'
                status, payload = request_json(url, 'GET', query('/ring', request_id='x'))
                self.assertEqual(status, 404, payload)
            finally:
                process.terminate()
                try:
                    process.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait(timeout=10)
                if process.stdout is not None:
                    process.stdout.close()


class ExtraRaceAndRestartTests(unittest.TestCase):
    def test_concurrent_requests_for_both_bells_coalesce_atomically(self):
        system = self.enterContext(pair_system())
        floor, sound = system.floor_url, system.sound_url
        prepare_ab(system)
        advance(floor, 'A', 8)
        advance(floor, 'B', 8)
        pos_a = read_bells(floor, 'A')[0]['position']
        pos_b = read_bells(floor, 'B')[0]['position']

        bodies = []
        for index in range(4):
            bodies.append({'pair_id': 'AB', 'meet_id': 'A', 'position': pos_a,
                           'request_id': f'conc-a-{index}'})
        for index in range(4):
            bodies.append({'pair_id': 'AB', 'meet_id': 'B', 'position': pos_b,
                           'request_id': f'conc-b-{index}'})

        with ThreadPoolExecutor(max_workers=8) as workers:
            futures = [workers.submit(request_json, sound, 'POST', '/ring', body)
                       for body in bodies]
            outcomes = [future.result(timeout=20) for future in futures]

        self.assertTrue(all(status == 200 for status, _ in outcomes), outcomes)
        receipts = [payload for _, payload in outcomes]
        self.assertTrue(all(receipt == receipts[0] for receipt in receipts), receipts)
        self.assertEqual(receipts[0]['ring_id'], 'ring-1')
        self.assertEqual(len(receipts[0]['bells']), 2)
        with sqlite3.connect(system.sound_db) as db:
            self.assertEqual(db.execute('SELECT COUNT(*) FROM rings').fetchone()[0], 1)
            self.assertEqual(db.execute('SELECT COUNT(*) FROM ring_bells').fetchone()[0], 2)

    def test_gate_after_forwarding_also_resolves_to_coalesced_ring(self):
        with TemporaryDirectory() as directory:
            work = Path(directory)
            with running(create_floor_server(work / 'floor.sqlite3')) as floor_server:
                floor_url = server_url(floor_server)
                version = standard_version(floor_url)
                create_meet(floor_url, 'A', version)
                create_meet(floor_url, 'B', version)
                register_pair(floor_url, pair_body())
                start_turn(floor_url, 'A', 0)
                start_turn(floor_url, 'B', 0)
                advance(floor_url, 'A', 8)
                pos_a = read_bells(floor_url, 'A')[0]['position']

                with relay_to(floor_url) as relay:
                    gate = RequestGate('/bells', after_forwarding=True)
                    relay.gate = gate
                    with running(create_sound_server(
                            work / 'sound.sqlite3', server_url(relay))) as sound_server:
                        sound_url = server_url(sound_server)
                        body = {'pair_id': 'AB', 'meet_id': 'A', 'position': pos_a,
                                'request_id': 'gated-after'}
                        with ThreadPoolExecutor(max_workers=1) as workers:
                            future = workers.submit(
                                request_json, sound_url, 'POST', '/ring', body)
                            try:
                                self.assertTrue(gate.reached.wait(timeout=5))
                                advance(floor_url, 'B', 8)
                                pos_b = read_bells(floor_url, 'B')[0]['position']
                            finally:
                                gate.release.set()
                            status, payload = future.result(timeout=15)
                        self.assertEqual(status, 200, payload)
                        self.assertEqual(
                            [(b['meet_id'], b['position']) for b in payload['bells']],
                            [('A', pos_a), ('B', pos_b)],
                        )

    def test_pair_registry_survives_floor_process_restart(self):
        with TemporaryDirectory() as directory:
            db = Path(directory) / 'floor.sqlite3'
            with service_process(create_floor_server, db) as floor_url:
                version = standard_version(floor_url)
                create_meet(floor_url, 'A', version)
                create_meet(floor_url, 'B', version)
                registered = register_pair(floor_url, pair_body())
            with service_process(create_floor_server, db) as reopened:
                self.assertEqual(
                    expect(reopened, 'GET', query('/bell-pairs', pair_id='AB'), 200),
                    registered,
                )
                expect(reopened, 'GET', query('/meet', meet_id='A'), 200)
                # The sound service can still resolve the pair over HTTP.
                with running(create_sound_server(
                        Path(directory) / 'sound.sqlite3', reopened)) as sound_server:
                    sound_url = server_url(sound_server)
                    start_turn(reopened, 'A', 0)
                    start_turn(reopened, 'B', 0)
                    advance(reopened, 'A', 8)
                    advance(reopened, 'B', 8)
                    pos_a = read_bells(reopened, 'A')[0]['position']
                    receipt = ring(sound_url, {
                        'pair_id': 'AB', 'meet_id': 'A', 'position': pos_a,
                        'request_id': 'after-floor-restart',
                    })
                    self.assertEqual(len(receipt['bells']), 2)


if __name__ == '__main__':
    unittest.main(verbosity=2)
