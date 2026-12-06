from tests.http_fixture import ServiceTestCase


class CloseoutTests(ServiceTestCase):
    def test_plan_order_and_independent_consumers_survive_reopen(self):
        published = self.rig.publish([
            {'turn_id': 'Z', 'speaker': '开篇', 'seconds': 8},
            {'turn_id': 'A', 'speaker': '回应', 'seconds': 6},
        ])
        self.rig.open(version=published['version'])
        self.rig.start(turn='Z')
        self.rig.advance(8, turn='Z')
        first = self.rig.bells()[0]
        self.rig.open(meet='B')
        self.rig.start(meet='B')
        self.rig.advance(8, meet='B')
        foreign = self.rig.bells(meet='B')[0]['position']
        self.rig.start(8, turn='A')
        self.rig.advance(14, turn='A')
        second, = self.rig.bells(after=first['position'])
        self.assertLess(first['position'], foreign)
        self.assertLess(foreign, second['position'])
        self.assertEqual(second['turn_id'], 'A')
        self.rig.expect(400, 'floor', 'GET', f'/bells?meet_id=A&after={foreign}')
        self.rig.expect(400, 'floor', 'GET', '/bells?meet_id=A&after=9999')
        self.rig.expect(400, 'floor', 'POST', '/bells/ack', {'meet_id': 'A', 'consumer_id': 'east', 'position': foreign})
        self.rig.expect(400, 'floor', 'POST', '/bells/ack', {'meet_id': 'A', 'consumer_id': 'east', 'position': 0})
        self.assertEqual(self.rig.ack('east', second['position']), second['position'])
        self.assertEqual(self.rig.ack('west', first['position']), first['position'])
        self.assertEqual(self.rig.bells(consumer_id='east'), [])
        self.assertEqual(self.rig.bells(consumer_id='west'), [second])
        summary = self.rig.expect(200, 'floor', 'POST', '/meets/close', {'meet_id': 'A'})
        self.assertEqual([(turn['turn_id'], turn['spoken_seconds'], turn['granted_seconds'])
                          for turn in summary['turns']], [('Z', 8, 0), ('A', 6, 0)])
        self.rig.restart()
        self.assertEqual(self.rig.ack('east', first['position']), second['position'])
        self.assertEqual(self.rig.ack('west', first['position']), first['position'])
        self.assertEqual(self.rig.bells(consumer_id='west'), [second])
        self.assertEqual(self.rig.expect(200, 'floor', 'POST', '/meets/close', {'meet_id': 'A'}), summary)
        self.assertEqual(self.rig.expect(200, 'floor', 'GET', '/meet?meet_id=A')['summary'], summary)

    def test_unfinished_and_unopened_turns_prevent_closeout(self):
        self.rig.open()
        self.rig.start()
        self.rig.expect(409, 'floor', 'POST', '/meets/close', {'meet_id': 'A'})
        self.rig.advance(8)
        self.assertEqual(len(self.rig.bells()), 1)
        self.assertEqual(self.rig.expect(409, 'floor', 'POST', '/meets/close', {'meet_id': 'A'})['error'], 'meet_incomplete')
        meet = self.rig.expect(200, 'floor', 'GET', '/meet?meet_id=A')
        self.assertIsNone(meet['summary'])
        self.assertEqual(meet['phase'], 'open')
        self.assertEqual(self.rig.start(8, turn='R2')['phase'], 'speaking')

    def test_same_turn_identifier_in_two_meets_is_independent(self):
        for meet in ('A', 'B'):
            self.rig.open(meet=meet)
            self.rig.start(meet=meet)
        self.rig.appeal()
        self.assertEqual(self.rig.advance(8, meet='A')['phase'], 'paused')
        self.assertEqual(self.rig.advance(8, meet='B')['phase'], 'finished')
        self.assertEqual(self.rig.advance(13, meet='A')['spoken_seconds'], 8)
        self.assertEqual(self.rig.bells(meet='A'), [])
        self.assertEqual([(bell['meet_id'], bell['turn_id'], bell['finished_at'])
                          for bell in self.rig.bells(meet='B')], [('B', 'R1', 8)])
        self.assertIn('暂停待裁决', self.rig.display(meet='A')['caption'])
        self.assertIn('正式结束', self.rig.display(meet='B')['caption'])
