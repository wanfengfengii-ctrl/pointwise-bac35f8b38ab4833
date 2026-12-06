from tests.http_fixture import ServiceTestCase, turn_key


class FloorTests(ServiceTestCase):
    def test_open_and_start_show_the_same_eight_seconds(self):
        meet = self.rig.open()
        self.assertIsNone(meet['current_turn'])
        self.assertEqual([turn['turn_id'] for turn in meet['turns']], ['R1', 'R2'])
        waiting = self.rig.display()
        self.assertEqual((waiting['phase'], waiting['remaining_seconds'], waiting['at']), ('not_started', 8, None))
        self.assertIn('待开', waiting['caption'])
        started = self.rig.start()
        self.assertEqual(started, self.rig.display())
        self.assertEqual((started['phase'], started['remaining_seconds'], started['spoken_seconds']), ('speaking', 8, 0))
        self.assertIn('剩余 8 秒', started['caption'])
        self.rig.expect(404, 'floor', 'GET', '/display?meet_id=A&turn_id=missing')

    def test_explicit_version_stays_bound_after_later_publication(self):
        older = self.rig.publish([{'turn_id': 'R1', 'speaker': '旧版开篇', 'seconds': 8}])
        self.rig.publish([{'turn_id': 'R1', 'speaker': '新版开篇', 'seconds': 12}])
        meet = self.rig.open(version=older['version'])
        self.rig.publish([{'turn_id': 'R1', 'speaker': '第三版开篇', 'seconds': 15}])
        self.assertEqual((meet['version'], meet['turns']), (older['version'], older['turns']))
        current = self.rig.start()
        self.assertEqual((current['remaining_seconds'], current['speaker']), (8, '旧版开篇'))
        self.assertIn('剩余 8 秒', current['caption'])

    def test_open_conflict_keeps_the_original_binding(self):
        original = self.rig.open()
        other = self.rig.publish([{'turn_id': 'Z', 'speaker': '另一轮', 'seconds': 9}])
        self.rig.expect(409, 'floor', 'POST', '/meets', {'meet_id': 'A', 'version': other['version']})
        self.rig.expect(404, 'floor', 'POST', '/meets', {'meet_id': 'B', 'version': 900})
        self.rig.expect(404, 'floor', 'GET', '/meet?meet_id=B')
        self.assertEqual(self.rig.expect(200, 'floor', 'GET', '/meet?meet_id=A'), original)

    def test_handoff_requires_the_prior_formal_bell(self):
        self.rig.open()
        second = turn_key(turn='R2')
        error = self.rig.expect(409, 'floor', 'POST', '/turns/start', {**second, 'at': 0})
        self.assertEqual(error['error'], 'turn_out_of_order')
        self.rig.start()
        self.assertEqual(self.rig.advance(6)['remaining_seconds'], 2)
        error = self.rig.expect(409, 'floor', 'POST', '/turns/start', {**second, 'at': 6})
        self.assertEqual(error['error'], 'prior_turn_not_finished')
        current = self.rig.expect(200, 'floor', 'GET', '/meet?meet_id=A')
        self.assertEqual((current['current_turn'], len(current['openings'])), ('R1', 1))
        self.assertEqual(self.rig.display(turn='R2')['phase'], 'not_started')
        self.assertEqual(self.rig.advance(7)['remaining_seconds'], 1)
        self.rig.expect(409, 'floor', 'POST', '/clock', {**second, 'at': 7})
        self.rig.advance(8)
        self.assertEqual(self.rig.start(8, turn='R2')['remaining_seconds'], 6)
        former = self.rig.display()
        self.rig.expect(409, 'floor', 'POST', '/clock', {**turn_key(), 'at': 9})
        self.assertEqual(self.rig.display(), former)
