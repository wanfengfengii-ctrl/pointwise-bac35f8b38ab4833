from tests.http_fixture import ServiceTestCase, appeal_key, turn_key


class AppealTests(ServiceTestCase):
    def setUp(self):
        super().setUp()
        self.rig.open()
        self.rig.start()

    def test_pause_gap_and_late_grant(self):
        self.rig.advance(3)
        self.assertEqual(self.rig.appeal()['status'], 'admitted')
        self.assertFalse(self.rig.ruling('grant', seconds=3)['ruling_delivered'])
        paused = self.rig.advance(8)
        self.assertEqual((paused['phase'], paused['remaining_seconds'], paused['spoken_seconds']), ('paused', 0, 8),
                         'APPEAL_BELL_PENDING_AT_LIMIT')
        self.assertIn('暂停待裁决', paused['caption'])
        self.assertEqual(self.rig.bells(), [], 'APPEAL_BELL_PENDING_AT_LIMIT')
        self.assertEqual(self.rig.advance(12)['spoken_seconds'], 8)
        self.assertTrue(self.rig.deliver(13)['ruling_delivered'])
        resumed = self.rig.display()
        self.assertEqual((resumed['phase'], resumed['spoken_seconds'], resumed['remaining_seconds']), ('speaking', 8, 3),
                         'APPEAL_GRANT_PRESERVES_SPEAKING_TIME')
        self.assertEqual(self.rig.advance(13), resumed)
        self.assertEqual(self.rig.advance(15)['remaining_seconds'], 1)
        self.assertEqual(self.rig.bells(), [])
        self.assertEqual(self.rig.advance(16)['phase'], 'finished')
        self.rig.advance(26)
        self.assertEqual([(bell['finished_at'], bell['spoken_seconds'], bell['granted_seconds'])
                          for bell in self.rig.bells()], [(16, 11, 3)])

    def test_old_clock_position_cannot_change_a_paused_turn(self):
        self.rig.appeal()
        self.rig.advance(8)
        observed = self.rig.advance(12)
        error = self.rig.expect(409, 'floor', 'POST', '/clock', {**turn_key(), 'at': 11})
        self.assertEqual(error['error'], 'clock_position_older')
        self.assertEqual(self.rig.display(), observed)
        self.assertEqual(self.rig.bells(), [])

    def test_identity_retry_and_invalid_rulings(self):
        admitted = self.rig.appeal()
        self.assertEqual(self.rig.appeal(), admitted)
        self.assertEqual(self.rig.appeal(409, reason='更换说明')['error'], 'appeal_identity_conflict')
        self.assertEqual(self.rig.appeal(409, turn_id='R2')['error'], 'appeal_identity_conflict')
        self.assertEqual(self.rig.appeal(409, appeal_id='A2')['error'], 'turn_appeal_exists')
        for invalid in ({'kind': 'grant', 'seconds': None}, {'kind': 'grant', 'seconds': 0},
                        {'kind': 'grant', 'seconds': True}, {'kind': 'grant', 'seconds': 1.5},
                        {'kind': 'deny', 'seconds': None}, {'kind': 'deny', 'seconds': 1}):
            with self.subTest(ruling=invalid):
                self.rig.expect(400, 'judge', 'POST', '/rulings', {**appeal_key(), **invalid})
        self.rig.expect(404, 'judge', 'POST', '/rulings', {**appeal_key(), 'appeal_id': 'missing', 'kind': 'deny'})
        self.assertEqual(self.rig.read_appeal(), admitted)
        first = self.rig.ruling('grant', seconds=3)
        for conflicting in ({'kind': 'deny'}, {'kind': 'grant', 'seconds': 4}):
            self.assertEqual(self.rig.expect(409, 'judge', 'POST', '/rulings', {**appeal_key(), **conflicting})['error'],
                             'ruling_conflict')
        self.assertEqual(self.rig.ruling('grant', seconds=3), first)

    def test_pause_and_lost_ruling_ack_survive_restarts(self):
        self.rig.appeal()
        paused = self.rig.advance(8)
        self.rig.ruling('grant', seconds=3)
        self.rig.restart()
        self.assertEqual(self.rig.display(), paused)
        self.assertEqual(self.rig.bells(), [])
        self.rig.relay.drop_ack = '/internal/rulings'
        pending = self.rig.deliver(13, status=202)
        self.assertFalse(pending['ruling_delivered'])
        self.assertEqual(self.rig.display()['remaining_seconds'], 3)
        self.rig.restart()
        self.assertFalse(self.rig.read_appeal()['ruling_delivered'])
        self.assertEqual(self.rig.ruling('grant', seconds=3), pending)
        self.assertTrue(self.rig.deliver(13)['ruling_delivered'])
        self.assertEqual(self.rig.display()['remaining_seconds'], 3)
        self.rig.advance(16)
        self.assertTrue(self.rig.deliver(20)['ruling_delivered'])
        self.assertEqual([(bell['finished_at'], bell['spoken_seconds']) for bell in self.rig.bells()], [(16, 11)])

    def test_denial_finishes_after_delivery(self):
        self.rig.appeal()
        self.assertEqual(self.rig.advance(8)['phase'], 'paused')
        self.rig.ruling('deny')
        self.assertEqual(self.rig.advance(12)['phase'], 'paused')
        self.assertEqual(self.rig.bells(), [])
        self.assertTrue(self.rig.deliver(13)['ruling_delivered'])
        self.assertEqual(self.rig.display()['phase'], 'finished')
        self.rig.deliver(20)
        self.assertEqual([(bell['finished_at'], bell['spoken_seconds'], bell['granted_seconds'])
                          for bell in self.rig.bells()], [(13, 8, 0)])

    def test_early_grant_keeps_the_original_remaining_seconds(self):
        self.rig.appeal()
        self.rig.ruling('grant', seconds=3)
        self.rig.deliver(4)
        self.assertEqual((self.rig.display()['spoken_seconds'], self.rig.display()['remaining_seconds']), (4, 7))
        self.assertEqual(self.rig.advance(8)['remaining_seconds'], 3)
        self.assertEqual(self.rig.bells(), [])
        self.rig.advance(11)
        self.assertEqual([bell['finished_at'] for bell in self.rig.bells()], [11])

    def test_early_denial_keeps_the_original_remaining_seconds(self):
        self.rig.appeal()
        self.rig.ruling('deny')
        self.rig.deliver(4)
        self.assertEqual((self.rig.display()['phase'], self.rig.display()['remaining_seconds']), ('speaking', 4))
        self.assertEqual(self.rig.bells(), [])
        self.rig.advance(8)
        self.assertEqual([bell['finished_at'] for bell in self.rig.bells()], [8])

    def test_formally_finished_current_turn_refuses_new_appeal(self):
        snapshot = self.rig.advance(8)
        original_bells = self.rig.bells()
        self.assertEqual(self.rig.expect(200, 'floor', 'GET', '/meet?meet_id=A')['current_turn'], 'R1')
        self.assertEqual(self.rig.appeal(409)['error'], 'turn_finished')
        self.assertEqual(self.rig.read_appeal()['status'], 'rejected')
        self.assertEqual(self.rig.display(), snapshot)
        self.assertEqual(self.rig.bells(), original_bells)
