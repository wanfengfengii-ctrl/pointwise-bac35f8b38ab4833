from tests.http_fixture import ServiceTestCase


class FormatTests(ServiceTestCase):
    def test_invalid_allowances_do_not_publish(self):
        baseline = self.rig.expect(200, 'floor', 'GET', '/formats')
        for seconds in (0, -1, True, 1.5, None):
            with self.subTest(seconds=seconds):
                result = self.rig.expect(400, 'floor', 'POST', '/formats', {
                    'turns': [{'turn_id': 'R1', 'speaker': '正方开篇', 'seconds': seconds}],
                })
                self.assertEqual(result['error'], 'invalid_format')
                self.assertEqual(self.rig.expect(200, 'floor', 'GET', '/formats'), baseline)

    def test_duplicate_turn_rejects_the_entire_format(self):
        baseline = self.rig.expect(200, 'floor', 'GET', '/formats')
        self.rig.expect(400, 'floor', 'POST', '/formats', {'turns': [
            {'turn_id': 'R1', 'speaker': '甲', 'seconds': 8},
            {'turn_id': 'R1', 'speaker': '乙', 'seconds': 6},
        ]})
        self.assertEqual(self.rig.expect(200, 'floor', 'GET', '/formats'), baseline)

    def test_initialize_reuses_standard_and_published_versions(self):
        standard = self.rig.standard()
        published = self.rig.publish([{'turn_id': 'S', 'speaker': '复议', 'seconds': 12}])
        self.rig.open(version=published['version'])
        self.rig.start(turn='S')
        self.rig.advance(4, turn='S')
        self.rig.restart()
        self.assertEqual(self.rig.standard(), standard)
        self.assertEqual(self.rig.expect(200, 'floor', 'GET', '/formats')['versions'],
                         [standard['version'], published['version']])
        self.assertEqual(self.rig.expect(200, 'floor', 'GET', f"/format?version={published['version']}"), published)
        self.assertEqual(self.rig.display(turn='S')['remaining_seconds'], 8)
        self.assertEqual(self.rig.expect(200, 'floor', 'GET', '/meet?meet_id=A')['version'], published['version'])
