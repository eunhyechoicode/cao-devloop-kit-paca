"""What devloop story tells about a Story without changing it: the minutes by step that stats counts."""
import unittest

from shared.story.records import write_record
from tests.helpers.story import S, StoryCase


class StatsTest(StoryCase):
    def test_minutes_by_step_and_who_sent_it_back(self):
        self.open()
        self.add('APPAI-457')
        self.st('sync')
        data = self.record()
        at = lambda minute: f'2026-12-17T03:{minute:02d}:00Z'
        step = lambda minute, status: {'at': at(minute), 'event': 'task', 'task': 'APPAI-457', 'status': status}
        data['history'] = [{'at': at(0), 'event': 'open'}, step(1, 'implementing'), step(5, 'review'),
                           step(7, 'filter'),
                           {'at': at(8), 'event': 'review', 'task': 'APPAI-457', 'stage': 'filter', 'verdict': 'FAIL'},
                           step(8, 'fixing'), step(10, 'review'), step(11, 'filter'),
                           step(12, 'done'),
                           {'at': at(20), 'event': 'merged'}]
        write_record(self.cfg, data)
        out = self.st('stats').splitlines()
        self.assertEqual(out[0], f'STATS {S} minutes=20.0 reviews_failed=1')
        self.assertEqual(out[1], 'APPAI-457 implementing=4.0 review=3.0 filter=2.0 fixing=2.0 '
                                 'failed=filter summary=Title 457')
        self.assertEqual(out[2], 'TOTAL implementing=4.0 review=3.0 filter=2.0 fixing=2.0')


if __name__ == '__main__':
    unittest.main()
