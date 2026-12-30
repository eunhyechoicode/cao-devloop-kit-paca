"""services/paca_receiver/board_reader.py: when the board is read and why, by a clock of the test's own."""
import json
import os
import queue
import shutil
import tempfile
import unittest
from unittest import mock

from services.paca_receiver.board_reader import board_reader_loop
from shared.store import Store
from tests.helpers.receiver import settings


class Stop(BaseException):
    """Ends the board reader of a test."""


class BoardEvents(queue.Queue):
    """Waiting for a board event costs no time: the clock of the test goes on instead."""

    def __init__(self):
        super().__init__()
        self.now = 0

    def get(self, block=True, timeout=None):
        try:
            return super().get(False)
        except queue.Empty:
            self.now += timeout or 0
            if self.now > 5000:   # a read that the test waits for does not come
                raise Stop from None
            raise


class BoardReaderTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.dir)
        self.cfg = settings(self.dir)
        self.store, self.board_events, self.reads = Store(self.cfg, 'devloop-paca-receiver'), BoardEvents(), []

    def record(self, key, state):
        os.makedirs(os.path.join(self.cfg['state_dir'], 'stories'), exist_ok=True)
        with open(os.path.join(self.cfg['state_dir'], 'stories', key + '.json'), 'w') as fh:
            json.dump({'story': key, 'state': state}, fh)

    def run_reader(self, *during):
        """Runs the board reader until it has read the board once for each of `during`, which are called in those reads.
        Returns the times of the reads and the reasons in the log."""
        left = list(during)

        def look(cfg, store):
            self.reads.append(self.board_events.now)
            waits = left.pop(0)()
            if not left:
                raise Stop
            return waits
        with mock.patch('services.paca_receiver.board_reader.read_board_and_hand_over', look), \
                self.assertRaises(Stop), mock.patch('time.monotonic', lambda: self.board_events.now):
            board_reader_loop(self.cfg, self.store, self.board_events)
        with open(self.store.path('log.md')) as fh:
            return self.reads, [line.split('the board is read: ')[1].strip() for line in fh if 'is read: ' in line]

    def test_the_board_is_read_at_the_start_and_at_the_interval(self):
        reads, why = self.run_reader(*[lambda: None] * 3)
        self.assertEqual((reads, why), ([5, 605, 1205], ['the start', 'the interval', 'the interval']))

    def test_board_events_that_wait_lead_to_one_read_and_one_during_a_read_to_one_more(self):
        def come(count):
            return lambda: [self.board_events.put({'event': 'task.updated'}) for _ in range(count)]
        reads, why = self.run_reader(come(3), come(1), come(0), come(0))
        self.assertEqual((reads, why), ([5, 5, 5, 605], ['the start', 'a board event', 'a board event',
                                                         'the interval']))
        with open(self.store.path('log.md')) as fh:
            self.assertEqual(fh.read().count('board event {"event": "task.updated"}'), 4)

    def test_the_end_of_a_story_leads_to_a_read(self):
        self.record('DEV-3', 'pr')
        others = [f'DEV-{n}' for n in range(4, 9)]
        reads, why = self.run_reader(lambda: self.record('DEV-3', 'merged'),
                                     lambda: [self.record(key, 'tasks') for key in others],
                                     lambda: [self.record(key, 'abandoned') for key in others], lambda: None)
        self.assertEqual((reads, why), ([5, 10, 610, 615], ['the start', 'a Story ended', 'the interval',
                                                            'a Story ended']))
        with open(self.store.path('log.md')) as fh:
            self.assertEqual([line.split(' UTC ')[1].strip() for line in fh if 'ended' in line], [
                'DEV-3 ended', 'the board is read: a Story ended', *(f'{key} ended' for key in others),
                'the board is read: a Story ended'])

    def test_the_end_of_a_story_that_started_after_the_last_read_leads_to_a_read(self):
        def open_stories(cfg):
            return ['DEV-3'] if self.board_events.now == 15 else []
        with mock.patch('services.paca_receiver.board_reader.open_stories', open_stories):
            reads, why = self.run_reader(lambda: None, lambda: None)
        self.assertEqual((reads, why), ([5, 20], ['the start', 'a Story ended']))

    def test_a_clearing_that_waits_leads_to_a_read_when_it_can_go_on(self):
        with mock.patch('services.paca_receiver.board_reader.clearing_can_go_on',
                        side_effect=[False, False, True]) as can_go_on:
            reads, why = self.run_reader(lambda: 'answer', lambda: None, lambda: None)
        self.assertEqual((reads, why), ([5, 20, 620], ['the start', 'the clearing goes on', 'the interval']))
        self.assertEqual(can_go_on.call_args[0], (self.cfg, 'answer'))

    def test_a_read_that_fails_does_not_end_the_board_reader(self):
        def fail():
            raise RuntimeError('no luck')
        reads, _ = self.run_reader(fail, lambda: None)
        self.assertEqual(reads, [5, 605])
        with open(self.store.path('log.md')) as fh:
            self.assertIn("the board reader goes on after an error: RuntimeError('no luck')", fh.read())


if __name__ == '__main__':
    unittest.main()
