"""How devloop-pr-watch starts: with the settings of its own table checked, and only these; and not beside an old
one. And how it goes on: with the settings as they are before each look, and how often a look tells the conductor the
same about an agent."""
import fcntl
import json
import os
import tempfile
import tomllib
import unittest
from contextlib import nullcontext
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

from setup.update.toml_text import toml_text
from services.pr_watch.watch import Look, find_standstills, find_stopped_stories, look_once, main
from shared.cao.api import CaoError
from shared.kit_folder import KIT_FOLDER as ROOT
from shared.program_state import PR_WATCH, ProgramState, find_program_state
from shared.reread_settings import SettingsReader
from shared.store import Store
from shared.story.records import open_stories
from tests.helpers.cao import Cao
from tests.helpers.github import GitHub

PROMPT = '- HEALTH developer d1 waiting_user: it shows a prompt that only a human can answer'
ERROR = '- HEALTH developer d1 error: CAO reports status error'


class Stop(BaseException):
    """Ends the loop of `run`."""


class StartTest(unittest.TestCase):
    def setUp(self):
        self.settings = tomllib.loads((ROOT / 'workplace.toml').read_text())

    def looks(self, command='once', old=False, look=lambda cfg, store, dry_run=False: ([], []), stopped=False):
        """How often devloop-pr-watch looked. The `look` itself is a stand-in, and so is the `old` program. A person has
        `stopped` it before with start.sh.
        The program holds its lock file open until it ends, so the test closes it."""
        with tempfile.TemporaryDirectory() as kit, \
                mock.patch.dict('os.environ', DEVLOOP_KIT=kit, no_proxy='127.0.0.1'), \
                mock.patch('sys.argv', ['pr_watch', *command.split()]), mock.patch('builtins.print') as self.print, \
                mock.patch('shared.program_state.open', lambda *args, **how: self.enterContext(open(*args, **how)),
                           create=True), \
                mock.patch('services.pr_watch.watch.look_once', side_effect=look) as look_once:
            self.look_once = look_once
            (Path(kit) / 'workplace.toml').write_text(toml_text(self.settings))
            if old:
                (Path(kit) / 'state' / 'watch').mkdir(parents=True)
                fcntl.flock(self.enterContext(open(f'{kit}/state/watch/watch.lock', 'w')), fcntl.LOCK_EX)
            if stopped:
                (Path(kit) / 'state' / 'devloop-pr-watch').mkdir(parents=True)
                (Path(kit) / 'state' / 'devloop-pr-watch' / 'stopped_by_person').touch()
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
                     'poll_error_limit', 'idle_team_seconds', 'no_progress_seconds'):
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

    def test_only_run_without_dry_run_is_the_program_that_runs(self):
        """What a look at it says during each of its looks and after them."""
        never, stop = ProgramState.NEVER_STARTED, ProgramState.STOPPED_BY_PERSON
        for command, stopped, program_state in (
                ('run', False, ProgramState.RUNS), ('run', True, ProgramState.RUNS), ('run --dry-run', False, never),
                ('run --dry-run', True, stop), ('once', False, never), ('once', True, stop)):
            found = []

            def look(cfg, store, dry_run=False):
                found.append(find_program_state(cfg, PR_WATCH)[0])
                return [], []

            def sleep(seconds):
                found.append(find_program_state(self.look_once.call_args.args[0], PR_WATCH)[0])
                if len(found) == 4:
                    raise Stop
            with self.subTest(command, stopped=stopped), mock.patch('time.sleep', sleep):
                with self.assertRaises(Stop) if 'run' in command else nullcontext():
                    self.looks(command, look=look, stopped=stopped)
                self.assertEqual(found, [program_state] * (4 if 'run' in command else 1))

    def test_the_heartbeat_has_the_time_at_which_it_is_written_and_none_comes_from_a_look_that_crashed(self):
        now, heartbeats = [datetime(2026, 12, 13, 12, tzinfo=timezone.utc)], []

        def read(cfg):
            heartbeats.append(Path(cfg['state_dir'], 'devloop-pr-watch', 'heartbeat').read_text()[11:19])

        def look(cfg, store, dry_run):
            read(cfg)
            now[0] += timedelta(seconds=7)
            if len(heartbeats) > 2:
                raise RuntimeError

        def sleep(seconds):
            read(self.look_once.call_args.args[0])
            now[0] += timedelta(seconds=seconds)
            if len(heartbeats) == 4:
                raise Stop
        with mock.patch('shared.program_state.utcnow', lambda: now[0]), mock.patch('time.sleep', sleep), \
                self.assertRaises(Stop):
            self.looks('run', look=look)
        self.assertEqual(heartbeats, ['12:00:00', '12:00:07', '12:00:07', '12:00:07'])

    def test_no_two_of_them_look_at_the_same_time(self):
        words = r'^another devloop-pr-watch is already running \(state/devloop-pr-watch/watch\.lock\)$'
        for first, second in (('once', 'run'), ('run', 'once'), ('run', 'run --dry-run'), ('once', 'once')):
            def look(cfg, store, dry_run=False):
                if self.look_once.call_count == 1:
                    with mock.patch('sys.argv', ['pr_watch', *second.split()]), \
                            self.assertRaisesRegex(SystemExit, words):
                        main()
                raise Stop
            with self.subTest(first, second=second):
                with self.assertRaises(Stop):
                    self.looks(first, look=look)
                self.assertEqual(self.look_once.call_count, 1)

    def test_beside_a_program_with_the_old_name_it_does_not_start(self):
        with self.assertRaisesRegex(SystemExit, '^OLD_PROGRAM devloop-watch, .* Stop it with '):
            self.looks(old=True)


class LookCase(unittest.TestCase):
    """Looks with a clock, and with CAO, GitHub, the gate and the alerts as stand-ins. The developer waits for a
    person."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.state, self.now = Path(folder.name), datetime(2026, 12, 13, 12, tzinfo=timezone.utc)
        shipped = tomllib.loads((ROOT / 'workplace.toml').read_text())
        self.cfg = {'kit': 'kit', 'state_dir': folder.name, 'owner_login': 'owner', 'base_branch': 'main',
                    'watch': shipped['watch'], 'team': shipped['team']}
        self.store, self.cao, self.alerts, self.taken = Store(self.cfg, 'devloop-pr-watch'), Cao(), [], True
        self.cao.terminals, self.cao.status_of = ['c1', 'd1', 'd2'], {'d1': 'waiting_user_answer'}
        self.write_team()
        (self.state / 'stories').mkdir()
        for patch in (mock.patch('services.pr_watch.watch.Cao', lambda cfg: self.cao),
                      mock.patch('services.pr_watch.watch.GitHubApp', lambda cfg: GitHub()),
                      mock.patch('services.pr_watch.watch.utcnow', lambda: self.now),
                      mock.patch('services.pr_watch.watch.ask_gate', lambda *_: (1, 'FAILED no answer')),
                      mock.patch('services.pr_watch.watch.notify_user',
                                 lambda cfg, store, title, *_: self.alerts.append(title) or self.taken)):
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


class HealthLineTest(LookCase):
    """What the looks tell the conductor. A line is told again after 30 minutes."""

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


class StandstillTest(LookCase):
    """The team stands still: what the user is told, and when. The rules have a test of their own."""
    IDLE, NOBODY = '[devloop] the team is idle, and K-8 could start', '[devloop] nobody works on K-1'
    NO_PROGRESS, STOPPED = '[devloop] K-1 makes no progress', '[devloop] K-1 stopped: HUMAN_DECISION'

    def setUp(self):
        super().setUp()
        self.cao.status_of, self.cfg['paca_receiver'] = {}, {'open_within_seconds': 900}
        self.receiver = self.state / 'devloop-paca-receiver'

    def text(self, minutes=0):
        """The time so many minutes ago."""
        return (self.now - timedelta(minutes=minutes)).strftime('%Y-%m-%dT%H:%M:%SZ')

    def receiver_wrote(self, **files):
        self.receiver.mkdir(exist_ok=True)
        for name, content in files.items():
            (self.receiver / f'{name}.json').write_text(content if isinstance(content, str) else json.dumps(content))

    def story_could_start(self, **fields):
        self.receiver_wrote(last_pass={'at': self.text(), 'problem': '',
                                       'startable_story': {'key': 'K-8', 'since': self.text()}, **fields})

    def story_is_open(self, **fields):
        self.write_story(**{'history': [{'at': self.text(), 'event': 'open'}], **fields})

    def told(self, *minutes):
        """What the user gets in each look, so many minutes after the one before."""
        out = []
        for waited in minutes:
            self.look(waited)
            out.append(self.alerts[:])
        return out

    def test_each_standstill_is_told_again_every_hour_until_it_is_gone_and_a_restart_repeats_nothing(self):
        for begin, end, before, title in (
                (self.story_could_start, lambda: self.story_could_start(startable_story=None), (0, 9), self.IDLE),
                (self.story_is_open, self.story_is_open, (0, 9), self.NOBODY),
                (lambda: self.write_story('HUMAN_DECISION'), self.story_is_open, (), self.STOPPED)):
            with self.subTest(title):
                self.setUp()
                begin()
                self.assertEqual(self.told(*before, 1, 5, 54, 1, 30),       # each look reads its files anew
                                 [[] for _ in before] + [[title], [], [], [title], []])
                end()
                self.assertEqual(self.told(5, 1), [[], []])
                begin()
                self.assertEqual(self.told(15), [[title]])

    def test_an_alert_that_no_channel_took_is_sent_again_at_the_next_look(self):
        self.story_could_start()
        self.taken = False
        self.assertEqual(self.told(11, 5), [[self.IDLE]] * 2)
        self.taken = True
        self.assertEqual(self.told(5, 5), [[self.IDLE], []])

    def test_nobody_works_becomes_no_progress_and_only_the_history_ends_it(self):
        self.story_is_open()
        self.receiver.mkdir()
        (self.receiver / 'stopped_by_person').touch()       # it silences only a Story that waits
        self.assertEqual(self.told(5, 10, 104, 1, 5), [[], [self.NOBODY], [self.NOBODY], [self.NO_PROGRESS], []])
        history = json.loads((self.state / 'stories' / 'K-1.json').read_text())['history']
        self.cao.status_of = {'d1': 'processing'}
        self.write_story(history=history, gate_wait=self.text(), updated_at=self.text())
        self.assertEqual(self.told(5), [[]])
        self.assertIn('no_progress:K-1', self.store.read('alerts.json', {}))

    def test_what_a_look_cannot_decide_keeps_its_time(self):
        idle = 'idle_team:K-8:unknown'
        for begin, hide, key in (
                (self.story_could_start, lambda: self.receiver_wrote(last_pass='{'), idle),
                (self.story_could_start, lambda: (self.receiver / 'last_pass.json').unlink(), idle),
                (self.story_could_start, lambda: (self.state / 'clearing.json').write_text('{'), idle),
                (self.story_is_open, lambda: setattr(self.cao, 'down', CaoError(500, 'no')), 'nobody_works:K-1')):
            self.setUp()
            begin()
            self.told(5, 10)
            sent = self.store.read('alerts.json', {})[key]
            hide()
            self.assertEqual(self.told(5), [[]])
            self.assertEqual(self.store.read('alerts.json', {})[key], sent)
        self.assertEqual(self.told(110)[0][-1:], [self.NO_PROGRESS])       # CAO is down still

    def test_after_a_pause_and_a_stop_of_the_receiver_the_times_start_anew(self):
        def pause(lasts):
            self.cfg['paused'] = lasts

        def stop_receiver(lasts):
            (self.receiver / 'stopped_by_person').touch() if lasts else (self.receiver / 'stopped_by_person').unlink()
        for begin, halt, title in ((self.story_could_start, pause, self.IDLE), (self.story_is_open, pause, self.NOBODY),
                                    (self.story_could_start, stop_receiver, self.IDLE)):
            with self.subTest(title, halt=halt.__name__):
                self.setUp()
                begin()
                self.told(1)
                halt(True)
                self.assertEqual(self.told(20, 200), [[], []])
                halt(False)
                self.assertEqual(self.told(1, 9, 1), [[], [], [title]])     # the file of before is there still

    def test_one_cause_is_told_once_whoever_told_it(self):
        self.story_is_open()
        self.cao.status_of = {'c1': 'waiting_user_answer'}
        conductor = '[devloop] the conductor needs attention'
        self.assertEqual(self.told(5, 150), [[conductor], [conductor]])
        self.cao.status_of = {'d1': 'waiting_user_answer'}      # of this one only the conductor hears
        self.assertEqual(self.told(5), [[self.NO_PROGRESS]])

    def test_an_error_of_another_server_is_told_at_once(self):
        paca, github, failing = 'paca 503: down', 'GitHub cannot be read: x', {'failing': self.text()}      # about Paca
        for problem, alerts, told in ((paca, {}, [self.IDLE]), ('paca 502: down', {}, []), (paca, failing, []),
                                      (github, failing, [self.IDLE]), (paca, failing, [])):
            self.story_could_start(problem=problem, startable_story={'key': 'K-8', 'since': self.text(60)})
            self.receiver_wrote(alerts=alerts)
            self.assertEqual(self.told(5), [told])

    def test_an_agent_that_worked_until_its_terminal_was_gone_worked_just_now(self):
        self.story_is_open()
        self.cao.status_of = {'d1': 'processing'}
        self.told(5, 60)
        self.cao.terminals = ['c1']
        self.assertEqual(self.told(5, 9, 1), [[], [], [self.NOBODY]])

    def test_a_pending_check_keeps_a_look_quiet_and_both_steps_read_the_open_records_once(self):
        pull_request = {'number': 7, 'head': 'a' * 40, 'state': 'open', 'merged': False, 'mergeable_state': 'clean',
                        'auto_merge': False, 'checks': {'ci': 'pending'}, 'approved_on_head': False, 'owner_items': [],
                        'required': ['ci']}
        self.story_is_open(state='pr', pr=7)
        with mock.patch('services.pr_watch.watch.snapshot', return_value=pull_request):
            self.assertEqual(self.told(5, 10), [[], []])
        with mock.patch('services.pr_watch.watch.open_stories', wraps=open_stories) as read:
            look = Look(self.cfg, self.store, False)
            find_stopped_stories(look)
            find_standstills(look)
        read.assert_called_once()

    def test_a_record_or_no_team_decides_before_the_file_of_the_receiver(self):
        self.story_could_start()
        (self.state / 'team.json').unlink()
        self.assertEqual(self.told(11), [[self.IDLE]])
        self.assertIn('idle_team:K-8:no_team', self.store.read('alerts.json', {}))
        (self.state / 'stories' / 'K-8.json').write_text(json.dumps({'story': 'K-8', 'state': 'merged'}))
        self.assertEqual(self.told(61), [[]])

    def test_wrong_settings_and_files_end_neither_the_look_nor_the_other_alerts(self):
        self.cao.status_of, self.cfg['paca_receiver'] = {'c1': 'error'}, {'open_within_seconds': 'x'}
        for files in ({'last_pass': 'null'}, {'last_pass': {'startable_story': {'key': 'K-8', 'since': 1e99}}},
                      {'waits': {'story': 'K-8'}, 'alerts': [], 'last_pass': {
                          'startable_story': {'key': 'K-8', 'since': self.text(60)}}}):
            self.store.write('alerts.json', {})
            self.receiver_wrote(**files)
            self.assertEqual(self.told(5), [['[devloop] the conductor needs attention']])
        self.assertIn('not known: TypeError', Path(self.store.path('log.md')).read_text())
        self.write_story('HUMAN_DECISION')
        self.store.write('alerts.json', {'story:K-1:x': {'first': 'bad', 'last_sent': 'bad'}})
        self.assertEqual(self.told(5), [['[devloop] the conductor needs attention', self.STOPPED]])

    def test_without_the_other_files_of_the_receiver_the_idle_team_is_told_all_the_same(self):
        self.story_could_start()
        self.receiver_wrote(waits='null', alerts='[]')
        self.assertEqual(self.told(11), [[self.IDLE]])

    def test_a_look_does_not_make_the_folder_of_the_receiver(self):
        self.assertEqual((self.told(60), self.receiver.exists()), ([[]], False))


if __name__ == '__main__':
    unittest.main()
