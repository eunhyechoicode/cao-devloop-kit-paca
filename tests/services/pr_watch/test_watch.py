"""How devloop-pr-watch starts: with the settings of its own table checked, and only these; and not beside an old
one. And how it goes on: with the settings as they are before each look, and how often a look tells the conductor the
same about an agent."""
import fcntl
import json
import os
import tempfile
import tomllib
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

from setup.update.toml_text import toml_text
from services.pr_watch.watch import look_once, main
from shared.cao.api import CaoError
from shared.kit_folder import KIT_FOLDER as ROOT
from shared.reread_settings import SettingsReader
from shared.store import Store
from tests.helpers.cao import Cao
from tests.helpers.github import GitHub

PROMPT = '- HEALTH developer d1 waiting_user: it shows a prompt that only a human can answer'
ERROR = '- HEALTH developer d1 error: CAO reports status error'


class Stop(BaseException):
    """Ends the loop of `run`."""


class StartTest(unittest.TestCase):
    def setUp(self):
        self.settings = tomllib.loads((ROOT / 'workplace.toml').read_text())

    def looks(self, command='once', old=False):
        """How often devloop-pr-watch looked. The look itself is a stand-in, and so is the `old` program.
        The program holds its lock file open until it ends, so the test closes it."""
        with tempfile.TemporaryDirectory() as kit, \
                mock.patch.dict('os.environ', DEVLOOP_KIT=kit, no_proxy='127.0.0.1'), \
                mock.patch('sys.argv', ['pr_watch', *command.split()]), mock.patch('builtins.print') as self.print, \
                mock.patch('services.pr_watch.watch.open', lambda *args: self.enterContext(open(*args)), create=True), \
                mock.patch('services.pr_watch.watch.look_once', return_value=([], [])) as look_once:
            self.look_once = look_once
            (Path(kit) / 'workplace.toml').write_text(toml_text(self.settings))
            if old:
                (Path(kit) / 'state' / 'watch').mkdir(parents=True)
                fcntl.flock(self.enterContext(open(f'{kit}/state/watch/watch.lock', 'w')), fcntl.LOCK_EX)
            main()
        return look_once.call_count

    def looks_of_run(self, *saved, command='run'):
        """`run` with one look more than texts are `saved`: each becomes workplace.local.toml while it sleeps. Returns
        the intervals that the looks had, the sleeps, and how often the user was alerted."""
        texts, sleeps = list(saved), []

        def sleep(seconds):
            sleeps.append(seconds)
            if not texts:
                raise Stop
            (Path(os.environ['DEVLOOP_KIT']) / 'workplace.local.toml').write_text(texts.pop(0))
        with mock.patch('time.sleep', sleep), self.assertRaises(Stop), \
                mock.patch('shared.reread_settings.notify_user', return_value=True) as notify:
            self.looks(command)
        intervals = [call.args[0]['watch']['interval_seconds'] for call in self.look_once.mock_calls]
        return intervals, sleeps, notify.call_count

    def test_a_saved_interval_holds_from_the_next_look_and_a_wrong_file_ends_nothing(self):
        saved = ['[watch]\ninterval_seconds = 47\n', '[watch]\ninterval_seconds = ', '[watch]\ninterval_seconds = 0\n',
                 '[watch]\ninterval_seconds = 48\n']
        intervals = [300, 47, 47, 47, 48]
        self.assertEqual(self.looks_of_run(*saved), (intervals, intervals, 1))
        self.assertEqual(self.looks_of_run(*saved, command='run --dry-run'), ([300] * 5, [300] * 5, 0))

    def test_a_reading_of_the_settings_that_fails_does_not_keep_it_from_looking(self):
        with mock.patch.object(SettingsReader, 'settings_for_this_round', side_effect=RuntimeError):
            self.assertEqual(self.looks_of_run(''), ([300, 300], [300, 300], 0))

    def test_a_missing_setting_of_its_own_stops_it_and_is_named(self):
        for name in ('interval_seconds', 'idle_no_report_seconds', 'processing_stall_seconds', 'renotify_seconds',
                     'poll_error_limit'):
            value = self.settings['watch'].pop(name)
            with self.assertRaisesRegex(SystemExit, rf'^configuration_error:\n- watch\.{name} is missing: .*\)$'):
                self.looks()
            self.settings['watch'][name] = value

    def test_the_test_alert_is_sent_only_with_right_settings_of_its_own(self):
        right = self.settings['watch']
        with mock.patch('services.pr_watch.watch.send_to_each_channel', return_value={'github': ''}) as notify:
            for name, value in (('notify_webhook_env', ['x']), ('notify_webhok_env', 'X')):
                self.settings['watch'] = {**right, name: value}
                with self.assertRaisesRegex(SystemExit, rf'^configuration_error:\n- watch\.{name} .*\)$'):
                    self.looks('test-notify')
            notify.assert_not_called()
            self.settings['watch'] = right
            self.looks('test-notify')
            notify.assert_called_once()

    def test_the_test_alert_says_of_each_channel_whether_it_took_it_and_fails_when_none_did(self):
        with tempfile.NamedTemporaryFile('w') as file:      # with mode 0600
            file.write('http://127.0.0.1:1/zq7-key')
            file.flush()
            self.settings['watch'].update(notify_webhook_file=file.name, notify_command='true')
            self.looks('test-notify')
            github, *others = [call.args[0] for call in self.print.mock_calls]
            self.assertRegex(github, '^github did not take the alert: failed:configuration_error: github_app[^\n]*$')
            webhook = 'webhook did not take the alert: failed:URLError'
            self.assertEqual(others, [webhook, 'command took the alert'])
            self.settings['watch']['notify_command'] = 'exit 3'
            with self.assertRaisesRegex(SystemExit, '^no channel took the alert; see state/devloop-pr-watch/log.md$'):
                self.looks('test-notify')
        self.assertEqual([call.args[0] for call in self.print.mock_calls],
                         [github, webhook, 'command did not take the alert: failed:3'])

    def test_a_wrong_setting_of_another_table_does_not_stop_it(self):
        self.settings['limits']['max_changed_lines'] = self.settings['mode'] = 'x'
        del self.settings['paca_receiver']['read_error_limit']
        self.assertEqual(self.looks(), 1)

    def test_beside_a_program_with_the_old_name_it_does_not_start(self):
        with self.assertRaisesRegex(SystemExit, '^OLD_PROGRAM devloop-watch, .* Stop it with '):
            self.looks(old=True)


class HealthLineTest(unittest.TestCase):
    """The developer waits for a person. What the looks tell the conductor, with CAO, GitHub, the gate and the alerts as
    stand-ins. A line is told again after 30 minutes."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.state, self.now = Path(folder.name), datetime(2026, 12, 13, 12, tzinfo=timezone.utc)
        shipped = tomllib.loads((ROOT / 'workplace.toml').read_text())
        self.cfg = {'kit': 'kit', 'state_dir': folder.name, 'owner_login': 'owner', 'base_branch': 'main',
                    'watch': shipped['watch'], 'team': shipped['team']}
        self.store, self.cao, self.alerts = Store(self.cfg, 'devloop-pr-watch'), Cao(), []
        self.cao.terminals, self.cao.status_of = ['c1', 'd1', 'd2'], {'d1': 'waiting_user_answer'}
        self.write_team()
        (self.state / 'stories').mkdir()
        for patch in (mock.patch('services.pr_watch.watch.Cao', lambda cfg: self.cao),
                      mock.patch('services.pr_watch.watch.GitHubApp', lambda cfg: GitHub()),
                      mock.patch('services.pr_watch.watch.utcnow', lambda: self.now),
                      mock.patch('services.pr_watch.watch.ask_gate', lambda *_: (1, 'FAILED no answer')),
                      mock.patch('services.pr_watch.watch.notify_user',
                                 lambda cfg, store, title, *_: self.alerts.append(title) or True)):
            patch.start()
            self.addCleanup(patch.stop)

    def write_team(self, **ids):
        ids = {'conductor': 'c1', 'developer': 'd1', **ids}
        (self.state / 'team.json').write_text(json.dumps(
            {'session': 's', 'roles': {role: {'id': terminal} for role, terminal in ids.items() if terminal}}))

    def write_story(self, stop=None, **fields):
        blocked = stop and {'reason': stop, 'at': 'x', 'step': 'tasks', 'note': 'n'}
        (self.state / 'stories' / 'K-1.json').write_text(json.dumps(
            {'story': 'K-1', 'state': 'tasks', 'blocked': blocked, **fields}))

    def look(self, minutes=5, dry_run=False):
        """The lines that the conductor gets from a look, so many minutes after the last one."""
        self.now += timedelta(minutes=minutes)
        self.cao.messages.clear()
        self.alerts.clear()
        look_once(self.cfg, self.store, dry_run)
        return [line for sent in self.cao.messages for line in sent['message'].splitlines() if line.startswith('- ')]

    def test_while_no_story_goes_on_a_line_that_stays_the_same_is_sent_once_whatever_its_minutes(self):
        line = '- HEALTH developer d1 processing_stall: processing with no output change for {} min'
        for stop in (None, 'HUMAN_DECISION', 'REFINEMENT', 'AFTER_MERGE'):
            with self.subTest(stop):
                self.setUp()
                self.cao.status_of = {'d1': 'processing'}
                if stop:
                    self.write_story(stop)
                self.assertEqual([self.look(), self.look(20), self.look(31), self.look(31)],
                                 [[], [line.format(20)], [], []])

    def test_while_a_story_goes_on_a_line_is_sent_again_after_the_time_of_the_setting(self):
        self.write_story()
        self.assertEqual([self.look(), self.look(), self.look(24), self.look(1), self.look()],
                         [[PROMPT], [], [], [PROMPT], []])
        self.write_story('DEPENDENCY')
        self.assertEqual(self.look(60), [])     # the conductor has it already

    def test_a_record_that_cannot_be_read_lets_the_line_repeat(self):
        (self.state / 'stories' / 'K-1.json').write_text('{')
        self.assertEqual([self.look(), self.look(30)], [[PROMPT], [PROMPT]])

    def test_another_kind_another_terminal_and_a_line_that_was_gone_are_sent_at_once(self):
        self.write_story('HUMAN_DECISION')
        self.assertEqual(self.look(), [PROMPT])
        self.cao.status_of['d1'] = 'error'
        self.assertEqual([self.look(), self.look(31)], [[ERROR], []])
        self.cao.status_of['d1'] = 'idle'
        self.assertEqual(self.look(), [])
        self.cao.status_of.update(d1='error', d2='error')
        self.assertEqual([self.look(), self.look()], [[ERROR], []])
        self.write_team(**{'developer': 'd2'})
        self.assertEqual([self.look(), self.look(31)], [[ERROR.replace('d1', 'd2')], []])

    def test_the_first_look_that_sees_a_story_go_on_sends_what_was_sent_while_none_did(self):
        for before in ('no Story', 'a stopped one'):
            with self.subTest(before):
                self.setUp()
                if before == 'a stopped one':
                    self.write_story('HUMAN_DECISION')
                self.assertEqual([self.look(), self.look()], [[PROMPT], []])
                self.write_story()
                self.assertEqual([self.look(), self.look()], [[PROMPT], []])
                self.write_story('HUMAN_DECISION')
                self.assertEqual(self.look(), [])
                self.write_story()      # it was sent last while a Story went on, 15 minutes ago
                self.assertEqual([self.look(), self.look(15)], [[], [PROMPT]])

    def test_a_look_that_could_not_read_the_agents_makes_no_line_gone_while_no_story_goes_on(self):
        def cao_is_down():
            self.cao.down = CaoError(500, 'no')

        for cannot_read in (cao_is_down, (self.state / 'team.json').unlink):
            for stop, after_it in (('HUMAN_DECISION', []), (None, [PROMPT])):       # None: the Story goes on
                with self.subTest(cannot_read=cannot_read.__name__, stop=stop):
                    self.cao.down = None
                    self.write_team()
                    self.store.write('alerts.json', {})
                    self.write_story(stop)
                    self.assertEqual(self.look(), [PROMPT])
                    cannot_read()
                    self.assertEqual(self.look(), [])
                    self.cao.down = None
                    self.write_team()
                    self.assertEqual(self.look(), after_it)

    def test_without_the_terminal_of_the_conductor_a_line_waits_in_the_queue_and_goes_out_once_it_is_there(self):
        for stop in ('HUMAN_DECISION', None):
            with self.subTest(stop):
                self.store.write('alerts.json', {})
                self.cao.status_of['d1'] = 'waiting_user_answer'
                self.write_story(stop)
                self.write_team(conductor=None)
                self.assertEqual(self.look(), [])
                self.cao.status_of['d1'] = 'idle'       # so no later look makes the line again
                self.write_team()
                self.assertEqual([self.look(), self.look()], [[PROMPT], []])

    def test_without_the_terminal_of_the_conductor_a_line_that_is_told_only_once_is_not_lost(self):
        self.cao.status_of['d1'] = 'idle'
        self.write_story(turned_off={'at': 'x', 'why': 'HOLD check_failed'}, pr=7)
        self.write_team(conductor=None)
        with mock.patch('builtins.print'):
            self.look(dry_run=True)     # saves neither the line nor that the user was alerted
        self.assertEqual((self.look(), self.alerts), ([], ['[devloop] K-1: auto-merge is not on any more']))
        self.assertEqual((self.look(), self.alerts), ([], []))
        self.write_team()
        self.assertEqual([self.look(), self.look()], [['- GATE turned_off: K-1 pr#7 HOLD check_failed'], []])

    def test_a_line_that_waits_in_the_queue_counts_as_sent(self):
        self.cao.before = CaoError(500, 'no')
        self.assertEqual(self.look(), [])
        self.cao.before = None
        self.assertEqual([self.look(), self.look(31)], [[PROMPT], []])

    def test_an_entry_from_before_the_terminal_was_kept_is_due_by_the_time_once_more(self):
        sent = self.now.isoformat()
        self.store.write('alerts.json', {'health:developer:waiting_user': {'first': sent, 'last_sent': sent}})
        self.assertEqual([self.look(29), self.look(1), self.look(31)], [[], [PROMPT], []])

    def test_while_no_story_goes_on_the_gate_and_the_alerts_to_the_user_repeat_all_the_same(self):
        self.write_story('HUMAN_DECISION', armed={'head': 'h'}, pr=7)
        self.cao.status_of['c1'] = 'error'
        gate = '- GATE not_checked: K-1 pr#7 auto-merge is on: FAILED no answer'
        conductor = '[devloop] the conductor needs attention'
        told = ['[devloop] K-1: auto-merge is on and the gate cannot check it', conductor]
        self.assertEqual((self.look(), self.alerts), ([gate, PROMPT], [*told, '[devloop] K-1 stopped: HUMAN_DECISION']))
        self.assertEqual((self.look(), self.alerts), ([], []))
        self.assertEqual((self.look(25), self.alerts), ([gate], told))
        self.cao.down = CaoError(500, 'no')
        self.assertEqual((self.look(), self.alerts), ([], []))
        self.cao.down = None
        self.assertEqual((self.look(), self.alerts), ([], [conductor]))     # its alert was resolved in between

    def test_a_pull_request_that_was_closed_before_the_first_look_is_told_once_and_compared_when_it_is_open_again(self):
        self.cao.status_of['d1'] = 'idle'
        self.write_story(state='pr', pr=7)
        closed = '- GITHUB closed: pr#7 closed without merge'

        def look_at(state, *feedback, dry_run=False):
            pull_request = {'number': 7, 'head': 'a' * 40, 'state': state, 'merged': False, 'mergeable_state': 'clean',
                            'auto_merge': False, 'checks': {}, 'approved_on_head': False, 'owner_items': [*feedback],
                            'required': []}
            with mock.patch('services.pr_watch.watch.snapshot', return_value=pull_request):
                return self.look(dry_run=dry_run)

        with mock.patch('builtins.print') as out:
            look_at('closed', dry_run=True)
        self.assertIn(closed, out.call_args_list[0].args[0])
        self.assertFalse(Path(self.store.path('github.json')).exists())
        self.assertEqual([look_at('closed'), look_at('closed'), look_at('open', 'comment:5')],
                         [[closed], [], ['- GITHUB human_feedback: pr#7 new feedback from a person: comment:5']])

    def test_a_dry_run_saves_nothing_of_a_line(self):
        with mock.patch('builtins.print') as out:
            self.assertEqual(self.look(dry_run=True), [])
        self.assertIn(PROMPT, out.call_args_list[0].args[0])
        self.assertFalse(Path(self.store.path('alerts.json')).exists())
        self.assertEqual(self.look(), [PROMPT])


if __name__ == '__main__':
    unittest.main()
