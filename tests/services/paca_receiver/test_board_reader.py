"""services/paca_receiver/board_reader.py: when the board is read and why, by a clock of the test's own."""
import json
import os
import queue
import shutil
import tempfile
import unittest
from unittest import mock

from services.paca_receiver.board_reader import board_reader_loop
from shared.kit_folder import KIT_FOLDER as ROOT
from shared.reread_settings import SettingsReader
from shared.settings import load
from shared.settings_check import check_settings
from shared.store import Store
from tests.helpers.receiver import SettingsStay, settings


class Stop(BaseException):
    """Ends the board reader of a test."""


class BoardEvents(queue.Queue):
    """Waiting for a board event costs no time: the clock of the test goes on instead. What `at` has for a time is
    called when a wait ends then, before the board event that it may put here is taken."""

    def __init__(self):
        super().__init__()
        self.now, self.at = 0, {}

    def get(self, block=True, timeout=None):
        try:
            return super().get(False)
        except queue.Empty:
            self.now += timeout or 0
            if self.now > 5000:   # a read that the test waits for does not come
                raise Stop from None
            self.at.pop(self.now, lambda: None)()
            return super().get(False)


class BoardReaderTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.dir)
        self.cfg = settings(self.dir)
        self.store, self.board_events, self.reads = Store(self.cfg, 'devloop-paca-receiver'), BoardEvents(), []
        self.given = []      # the settings of each read
        self.settings_reader = SettingsStay(self.cfg)

    def record(self, key, state):
        os.makedirs(os.path.join(self.cfg['state_dir'], 'stories'), exist_ok=True)
        with open(os.path.join(self.cfg['state_dir'], 'stories', key + '.json'), 'w') as fh:
            json.dump({'story': key, 'state': state}, fh)

    def read_settings_from_files(self):
        """The settings are those that the kit is shipped with, and what save() has written."""
        shutil.copy(ROOT / 'workplace.toml', self.dir)
        self.settings_reader = SettingsReader(load(self.dir), self.store, lambda cfg: check_settings(cfg)[0])

    def save(self, text):
        with open(os.path.join(self.dir, 'workplace.local.toml'), 'w') as fh:
            fh.write(text)

    def run_reader(self, *during):
        """Runs the board reader until it has read the board once for each of `during`, which are called in those reads.
        Returns the times of the reads and the reasons in the log."""
        left = list(during)

        def look(cfg, store):
            self.reads.append(self.board_events.now)
            self.given.append(cfg)
            waits = left.pop(0)()
            if not left:
                raise Stop
            return waits
        with mock.patch('services.paca_receiver.board_reader.read_board_and_hand_over', look), \
                self.assertRaises(Stop), mock.patch('time.monotonic', lambda: self.board_events.now):
            board_reader_loop(self.settings_reader, self.store, self.board_events)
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

    def test_each_turn_writes_the_heartbeat_before_it_waits_and_works(self):
        heartbeats = []
        with mock.patch('services.paca_receiver.board_reader.write_heartbeat',
                        lambda store: heartbeats.append((self.board_events.now, store))):
            self.run_reader(lambda: None, lambda: None)
        self.assertEqual(heartbeats, [(now, self.store) for now in range(0, 605, 5)])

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

    def test_a_saved_interval_holds_from_the_next_turn_and_a_broken_file_ends_nothing(self):
        self.read_settings_from_files()
        self.board_events.at = {300: lambda: self.save('[paca_receiver]\nread_interval_seconds = 200\n'),
                                350: lambda: self.save('[paca_receiver]\nread_interval_seconds = ')}
        with mock.patch('shared.reread_settings.notify_user', return_value=True) as notify:
            reads, why = self.run_reader(*[lambda: None] * 4)
        self.assertEqual((reads, why), ([5, 300, 500, 700], ['the start', *['the interval'] * 3]))
        notify.assert_called_once()

    def test_an_alert_of_a_wrong_file_that_no_channel_took_is_not_tried_at_each_turn(self):
        self.read_settings_from_files()
        self.board_events.at, tries = {100: lambda: self.save('x')}, []

        def notify_user(*args):
            tries.append(self.board_events.now)
            return len(tries) == 3
        with mock.patch('shared.reread_settings.notify_user', notify_user):
            self.run_reader(*[lambda: None] * 3)
        self.assertEqual((self.reads, tries), ([5, 605, 1205], [100, 400, 700]))

    def test_a_read_has_what_was_saved_before_its_board_event_and_not_what_is_saved_during_it(self):
        self.read_settings_from_files()
        self.board_events.at = {100: lambda: (self.save('paused = true\n'), self.board_events.put({}))}
        during = []
        reads, _ = self.run_reader(lambda: None, lambda: (self.save('paused = false\n'),
                                                          during.append(self.given[-1]['paused'])), lambda: None)
        self.assertEqual((reads, during), ([5, 100, 700], [True]))
        self.assertEqual([cfg['paused'] for cfg in self.given], [False, True, False])

    def test_a_reading_of_the_settings_that_fails_loses_no_board_event(self):
        self.board_events.at = {100: lambda: self.board_events.put({})}
        with mock.patch.object(self.settings_reader, 'settings_for_this_round', side_effect=RuntimeError('no luck')):
            reads, why = self.run_reader(lambda: None, lambda: None)
        self.assertEqual((reads, why, self.given), ([5, 100], ['the start', 'a board event'], [self.cfg] * 2))
        with open(self.store.path('log.md')) as fh:
            self.assertIn('not read again, the last good ones stay: RuntimeError: no luck', fh.read())


if __name__ == '__main__':
    unittest.main()
