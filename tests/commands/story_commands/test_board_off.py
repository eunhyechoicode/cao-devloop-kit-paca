"""The commands of devloop story with the board switched off."""
import os
import tomllib
import unittest
from unittest import mock

from commands.gate.facts import board_differences
from commands.merge_gate import fetch_and_decide
from shared.paca.api import Paca
from shared.story.claims import Claims
from shared.story.records import read_record
from tests.helpers.paca import uid
from tests.helpers.story import ROOT, S, StoryCase, sha


class NoBoardTest(StoryCase):
    """The kit without a board: the example settings with only the switch changed, and a Paca that nobody may call."""

    def setUp(self):
        super().setUp()
        with open(os.path.join(ROOT, 'workplace.local.example.toml'), 'rb') as fh:
            self.cfg['paca'].update(tomllib.load(fh)['paca'], enabled=False)
        for name in [name for name, value in vars(Paca).items() if callable(value)]:
            patch = mock.patch.object(Paca, name, side_effect=AssertionError(f'Paca.{name} was called'))
            patch.start()
            self.addCleanup(patch.stop)

    def other(self, cmd, *args, code=0):
        return self.run_cli(cmd, '--story', 'APPAI-500', *args, code=code)

    def test_one_story_is_merged_and_the_next_one_given_up(self):
        start = ('--summary', 'x', '--branch', 'b', '--base-sha', sha(1))
        self.open()
        self.assertIn(f'EXISTS {S}', self.open(code=1))
        self.assertIn(f'REFUSED ACTIVE {S}: one Story at a time', self.other('open', *start, code=1))
        self.st('add-task', '--task', 'APPAI-457', '--summary', 'a')
        self.assertIn('SYNC_SKIPPED', self.st('sync'))
        self.st('planned')
        self.do_task('APPAI-457', 10)
        self.assertEqual(self.next(), 'ALL_DONE')
        self.st('pr', '--number', '7', '--head', sha(20))
        self.to_gate()
        self.assertTrue(self.next().startswith('GATE'))
        with mock.patch('commands.merge_gate.story_pull'), \
                mock.patch('shared.github.api.GitHubApp', side_effect=ConnectionError), \
                self.assertRaises(ConnectionError):
            fetch_and_decide(self.cfg, S)              # the settings do not stop it: it asks GitHub
        self.assertEqual(board_differences(self.cfg, self.record()), [])
        self.merged = True
        self.st('merged')
        self.st('result', '--tests', 'all passed')
        for step in ('field', 'comment'):
            self.st('reported', '--step', step)
        self.st('close', '--result', 'merged')
        self.assertEqual(self.next(), 'CLOSED merged')
        self.other('open', *start)
        self.other('add-task', '--task', 'APPAI-501', '--summary', 'b')
        self.other('sync')
        self.other('planned')
        self.other('task', '--task', 'APPAI-501', '--status', 'implementing', '--lane', 'hard')
        self.other('block', '--reason', 'HUMAN_DECISION', '--note', 'not wanted any more')
        self.other('close', '--result', 'abandoned')
        self.assertEqual(self.other('next').strip(), 'CLOSED abandoned')
        for name in (S, 'APPAI-500'):
            self.assertTrue(all(session['end'] for session in read_record(self.cfg, name)['sessions']))
        self.assertEqual([(claim['story'], claim['story_id'], claim['state']) for claim in Claims(self.cfg).all()],
                         [(S, None, 'accepted'), ('APPAI-500', None, 'accepted')])

    def test_a_story_that_was_handed_over_before_the_board_went_off_is_opened(self):
        Claims(self.cfg).put(S, uid(556), 'delivered')
        self.open()
        self.assertIsNone(self.record()['story_id'])

    def test_a_board_that_is_switched_on_leaves_the_story_as_it_is(self):
        self.open()
        before = self.record()
        self.cfg['paca']['enabled'] = True
        for cmd in (('sync',), ('ack', '--note', 'n'), ('close', '--result', 'merged')):
            self.assertIn(f'REFUSED {S} was opened with the board off', self.st(*cmd, code=1))
        self.assertEqual(self.record(), before)

    def test_wrong_settings_still_stop_the_start(self):
        self.cfg['clones']['task_reviewer'] = '/srv/reviewer'
        self.assertIn('clones.task_reviewer is from an older kit', self.open(code=1))
        self.assertNotIn('paca', self.open(code=1))


if __name__ == '__main__':
    unittest.main()
