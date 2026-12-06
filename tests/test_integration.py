from concurrent.futures import ThreadPoolExecutor
import unittest

from tests.http_fixture import RequestGate, ServiceTestCase, run_demo


class IntegrationTests(ServiceTestCase):
    def setUp(self):
        super().setUp()
        self.rig.open()
        self.rig.start()

    def test_finalization_wins_after_a_preliminary_turn_read(self):
        gate = RequestGate('/internal/admissions', after_forwarding=False)
        self.rig.relay.gate = gate
        with ThreadPoolExecutor(max_workers=1) as worker:
            filing = worker.submit(self.rig.appeal, 409)
            try:
                self.assertTrue(gate.reached.wait(timeout=5), 'Admission did not reach the HTTP relay')
                self.assertEqual(self.rig.read_appeal()['status'], 'pending')
                self.assertEqual(self.rig.advance(8)['phase'], 'finished')
                self.assertEqual(len(self.rig.bells()), 1)
            finally:
                gate.release.set()
            self.assertEqual(filing.result(timeout=5)['error'], 'turn_finished')
        self.assertEqual(self.rig.appeal(409)['error'], 'turn_finished')
        self.assertEqual([bell['finished_at'] for bell in self.rig.bells()], [8])

    def test_registered_admission_blocks_bell_while_ack_is_in_flight(self):
        gate = RequestGate('/internal/admissions', after_forwarding=True)
        self.rig.relay.gate = gate
        with ThreadPoolExecutor(max_workers=1) as worker:
            filing = worker.submit(self.rig.appeal)
            try:
                self.assertTrue(gate.reached.wait(timeout=5), 'Admission did not reach the HTTP relay')
                self.assertEqual(self.rig.read_appeal()['status'], 'pending')
                self.assertEqual(self.rig.advance(8)['phase'], 'paused')
                self.assertEqual(self.rig.bells(), [])
            finally:
                gate.release.set()
            self.assertEqual(filing.result(timeout=5)['status'], 'admitted')
        self.rig.ruling('grant', seconds=3)
        self.rig.deliver(13)
        self.assertEqual(self.rig.display()['remaining_seconds'], 3)
        self.rig.advance(16)
        self.assertEqual([(bell['finished_at'], bell['spoken_seconds']) for bell in self.rig.bells()], [(16, 11)])

    def test_lost_admission_ack_returns_pending_and_can_be_recovered(self):
        self.rig.relay.drop_ack = '/internal/admissions'
        self.assertEqual(self.rig.appeal(202)['status'], 'pending')
        self.assertEqual(self.rig.advance(8)['phase'], 'paused')
        self.assertEqual(self.rig.bells(), [])
        self.rig.restart()
        self.assertEqual(self.rig.appeal()['status'], 'admitted')
        self.rig.ruling('deny')
        self.rig.deliver(13)
        self.assertEqual([bell['finished_at'] for bell in self.rig.bells()], [13])


class InvitationalDayTests(unittest.TestCase):
    def test_published_plan_to_closeout_over_http(self):
        responses = run_demo(emit=False)
        self.assertEqual(responses['close']['version'], responses['publish']['version'])
        self.assertEqual(responses['close']['meet_id'], 'Inaugural')
