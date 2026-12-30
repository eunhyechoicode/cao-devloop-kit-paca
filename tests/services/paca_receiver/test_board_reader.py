"""services/paca_receiver/board_reader.py: when the board is read and why, by a clock of the test's own."""
import json
import os
import queue
import shutil
import tempfile
import unittest
from unittest import mock

from services.paca_receiver.board_reader import board_reader_loop
from services.paca_receiver.board_webhook import check_webhook
from shared.kit_folder import KIT_FOLDER as ROOT
from shared.reread_settings import SettingsReader
from shared.settings import load
from shared.settings_check import check_settings
from shared.store import Store
from tests.helpers.paca import CONDUCTOR, DANA, STATUS, activity, block, uid
from tests.helpers.receiver import SECRET, DraftCase, SettingsStay, body, settings, signed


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

    def come(self, *names):
        """Board events with all that one has; the ids of the task and of the comment have its place in `names`."""
        for number, name in enumerate(names):
            event = {'event': name, 'task_id': uid(100 + number), 'task_alias': f'DEV-{number}', 'actor_id': DANA,
                     'actor': DANA}
            self.board_events.put(dict(event, comment_id=uid(800 + number)) if 'comment' in name else event)

    def test_each_new_comment_is_checked_before_the_one_read_of_its_turn(self):
        reads_before, comment = [], 'task.comment.added'
        with mock.patch('services.paca_receiver.board_reader.start_by_comment',
                        side_effect=lambda *args: reads_before.append(len(self.reads))) as check:
            reads, why = self.run_reader(lambda: self.come('task.updated', comment, 'task.created', comment),
                                         lambda: self.come(comment), lambda: None, lambda: None)
        self.assertEqual(check.mock_calls, [mock.call(self.cfg, self.store, uid(100 + number), uid(800 + number))
                                            for number in (1, 3, 0)])
        self.assertEqual(reads_before, [1, 1, 2])
        self.assertEqual((reads, why), ([5, 5, 5, 605], ['the start', 'a board event', 'a board event',
                                                         'the interval']))

    def test_an_error_with_one_comment_ends_neither_the_check_of_the_next_nor_the_read(self):
        with mock.patch('services.paca_receiver.board_reader.start_by_comment',
                        side_effect=[KeyError('type'), None]) as check:
            reads, why = self.run_reader(lambda: self.come(*['task.comment.added'] * 2), lambda: None)
        self.assertEqual([call.args[3] for call in check.mock_calls], [uid(800), uid(801)])
        self.assertEqual((reads, why), ([5, 5], ['the start', 'a board event']))
        with open(self.store.path('log.md')) as fh:
            self.assertIn(f"the check of the comment {uid(800)} ended with an error: KeyError('type')", fh.read())


class CommentOnADraftTest(DraftCase):
    """The webhook of a new comment, from its check to the read of the board, with the real start against the stand-in
    for Paca."""

    def status_at_the_read(self):
        """DANA comments "start" on the draft. Returns the status of the draft when the board is read after that."""
        self.cfg.update(settings(self.dir), paca=self.conf)
        self.server.activities[20] = [activity(25, 'comment', DANA, 'Dana Kim', [block('paragraph', 'start')])]
        raw = body('task.comment.added', task_id=uid(120), data={'comment_id': uid(525)})
        board_events, found = BoardEvents(), []
        board_events.put(check_webhook(self.cfg, SECRET.encode(), signed(raw), lambda n: raw[:n])[2])

        def look(cfg, store):
            found.append(self.draft['status_id'])
            raise Stop
        with mock.patch('services.paca_receiver.board_reader.read_board_and_hand_over', look), \
                self.assertRaises(Stop):
            board_reader_loop(SettingsStay(self.cfg), Store(self.cfg, 'devloop-paca-receiver'), board_events)
        return found

    def test_the_read_finds_the_draft_that_a_comment_started(self):
        self.assertEqual(self.status_at_the_read(), [STATUS['Todo']])
        self.assertEqual(self.draft['assignee_ids'], [CONDUCTOR])

    def test_without_the_analyst_a_comment_leads_to_no_request(self):
        self.conf['accounts']['analyst'] = ''
        self.assertEqual(self.status_at_the_read(), [STATUS['Refinement']])
        self.assertEqual((self.server.seen, self.sent()), ([], []))


if __name__ == '__main__':
    unittest.main()
