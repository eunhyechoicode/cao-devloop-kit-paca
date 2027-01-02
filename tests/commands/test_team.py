"""commands/team.py: what `up` writes into the record of an open Story about the agents that it starts."""
import contextlib
import io
import json
import os
import re
import shutil
import tempfile
import time
import unittest
from datetime import datetime
from fnmatch import fnmatch
from pathlib import Path
from threading import Thread
from unittest import mock

from commands.team import do_install, do_status, do_up
from shared.cao.api import CaoError
from shared.clock import time_text_with_milliseconds, utcnow
from shared.kit_folder import KIT_FOLDER as ROOT
from shared.settings import load
from shared.story.claims import Claims
from shared.story.records import file_locked, record_path
from shared.team.record import read_team, team_file
from shared.team.roles import ROLE_ORDER
from shared.write_file import write_in_one_step
from tests.helpers.conversations import write_claude_code_file
from tests.helpers.story import S, StoryCase

CONDUCTOR, DEVELOPER, HARD, REVIEWER = ROLE_ORDER[:4]


class Machine:
    """Stands in for tmux and systemctl, which are only asked. `panes` is {session: [(dead, start command, folder)]} and
    `units` {unit: (state, folder)}; None when the machine does not have that program."""

    def __init__(self):
        self.panes, self.units, self.questions = {}, {}, 0

    def answer(self, command, **how):
        self.questions += 1
        if tuple(command[:3]) == ('tmux', '-u', 'list-panes'):
            return mock.Mock(stdout=self.list_panes(target=command[5], text=command[7]))
        if tuple(command[:3]) == ('systemctl', '--user', 'show'):
            return mock.Mock(stdout=self.show(command[-1], command[3:-1]))
        raise AssertionError('a program of this machine was started')

    def list_panes(self, target, text):
        if self.panes is None:
            raise FileNotFoundError
        panes = {f'={session}:': panes for session, panes in self.panes.items()}.get(target, [])
        match = re.search(r'#\{m:(.*),#\{pane_start_command\}\}', text)
        return ''.join(text.replace(match[0], str(int(fnmatch(start, match[1])))).replace('#{pane_dead}', str(dead))
                       .replace('#{session_path}', str(folder)) + '\n' for dead, start, folder in panes)

    def show(self, unit, names):
        if self.units is None:
            raise FileNotFoundError
        values = zip(('ActiveState', 'WorkingDirectory'), self.units.get(unit, ('inactive', '')))
        return ''.join(f'{name}={value}\n' for name, value in values if name in names)


class UpWithOpenStoryTest(StoryCase):
    def setUp(self):
        super().setUp()
        self.folder = Path(self.tmp.name).resolve()
        for role in ROLE_ORDER:
            self.cfg['team'][role]['workdir'] = str(self.folder / role)
            (self.folder / role).mkdir()
        self.running, self.began, self.writes_at_once, self.while_starting = list(ROLE_ORDER), {}, True, []
        self.started = []       # the profiles
        self.cao = mock.Mock(post=lambda path, params, timeout: self.start(params['agent_profile']),
                             session_terminals=lambda name: [
                                 {'id': f'id-{role}', 'agent_profile': f"{self.cfg['team']['name']}-{role}"}
                                 for role in self.running])
        for patch in (mock.patch.dict(os.environ, HOME=self.tmp.name, CAO_HOME_DIR=self.tmp.name),
                      mock.patch('commands.team.Cao', lambda cfg: self.cao)):
            patch.start()
            self.addCleanup(patch.stop)
        write_claude_code_file(self.cfg, 'the-first', self.folder / DEVELOPER, '2026-01-02T03:04:05.250Z')
        self.open()

    def start(self, profile):
        """CAO starts this agent, whose conversation begins at once. The reviewer's start fails."""
        self.started.append(profile)
        role = profile.partition('-')[2]
        if role == REVIEWER:
            raise CaoError(500, 'broken')
        self.running.append(role)
        self.began[role] = time_text_with_milliseconds(utcnow())
        if self.writes_at_once:
            write_claude_code_file(self.cfg, f'new-{role}', self.folder / role, self.began[role])
        while self.while_starting:
            self.while_starting.pop()()
        time.sleep(0.005)       # CAO answers later than that: a start that is taken then is too late
        return {'id': f'id-{role}'}

    def up(self, *gone, add_missing=True):
        self.running = [role for role in self.running if role not in gone]
        with contextlib.redirect_stdout(io.StringIO()):
            do_up(self.cfg, add_missing)

    def entries(self, role):
        return [entry for entry in self.record()['sessions'] if entry['role'] == role]

    def assert_new_entry(self, role, first_session_id):
        first, second = self.entries(role)
        self.assertEqual((first['session_id'], first['end']), (first_session_id, second['start']))
        self.assertEqual((second['session_id'], second['provider'], second['end']),
                         (f'new-{role}', 'claude_code', None))
        self.assertLessEqual(*map(datetime.fromisoformat, (second['start'], self.began[role])))

    def test_each_agent_that_was_started_has_a_new_entry_also_when_a_later_start_fails(self):
        with self.assertRaisesRegex(SystemExit, f'FAILED add {REVIEWER}'):
            self.up(DEVELOPER, HARD, REVIEWER)
        self.assert_new_entry(DEVELOPER, 'the-first')
        self.assert_new_entry(HARD, {'not_recorded': 'no conversation file fits'})
        self.assertEqual([len(self.entries(role)) for role in (CONDUCTOR, REVIEWER)], [1, 1])

    def up_with_no_agent(self, returncode=0):
        def launch(command, **how):
            if '--agents' not in command:       # git, when the Story is opened meanwhile; tmux and systemctl
                return mock.Mock(returncode=1, stdout='')
            self.start(command[command.index('--agents') + 1])
            return mock.Mock(returncode=returncode, stderr='failed')
        with mock.patch('subprocess.run', launch), self.assertRaises(SystemExit):
            self.up(*ROLE_ORDER, add_missing=False)

    def test_the_first_agent_of_a_new_session_has_one_too(self):
        self.up_with_no_agent()
        self.assert_new_entry(CONDUCTOR, {'not_recorded': 'no conversation file fits'})

    def test_cao_starts_and_finds_each_agent_by_the_name_of_the_team_and_its_role(self):
        for name in ('devloop', 'old'):
            self.cfg['team']['name'], self.running, self.started = name, list(ROLE_ORDER), []
            self.up()
            self.assertEqual({role: agent['profile'] for role, agent in read_team(self.cfg)['roles'].items()},
                             {role: f'{name}-{role}' for role in ROLE_ORDER})
            os.remove(team_file(self.cfg))      # the ids are the same with the next name
            self.up_with_no_agent()
            self.assertEqual(self.started, [f'{name}-{role}' for role in (CONDUCTOR, DEVELOPER, HARD, REVIEWER)])
            os.remove(team_file(self.cfg))      # with the Story open, the next name would be refused

    def test_each_agent_that_is_started_gets_the_group_that_follows_from_the_teams_name(self):
        shutil.copy(ROOT / 'workplace.toml', self.folder)
        (self.folder / 'workplace.local.toml').write_text('[team]\nname = "old"\n')
        settings = load(str(self.folder))
        self.cfg['cao'], self.cfg['team']['name'] = settings['cao'], settings['team']['name']
        self.up_with_no_agent()
        self.assertEqual(self.cao.patch.mock_calls, [mock.call(f'/terminals/id-{role}/group', {'group': ['old']})
                                                     for role in (CONDUCTOR, DEVELOPER, HARD)])

    def assert_changed_name_is_refused(self, why):
        for command in (do_install, do_status, lambda cfg: do_up(cfg, False), lambda cfg: do_up(cfg, True)):
            with mock.patch('subprocess.run', Machine().answer), \
                    self.assertRaisesRegex(SystemExit, f'REFUSED team.name was changed, and {why}\n.*close '
                                           "the team's session in CAO, change team.name, run bin/devloop team install"):
                command(self.cfg)

    def test_a_start_that_ends_early_leaves_the_name_of_the_team_whose_agents_run(self):
        os.remove(record_path(self.cfg, S))
        terminals, no_terminal = self.cao.session_terminals, mock.patch('commands.team.wait_for', return_value=None)
        for has_record in (True, False):
            for returncode, appears, runs in ((0, contextlib.nullcontext(), (CONDUCTOR, DEVELOPER, HARD)),
                                              (0, no_terminal, (CONDUCTOR,)), (1, no_terminal, (CONDUCTOR,))):
                self.cfg['team']['name'], self.running = 'devloop', list(ROLE_ORDER)
                self.cao.session_terminals = terminals
                with mock.patch('subprocess.run', Machine().answer):    # the record still names blue
                    self.up()
                if not has_record:
                    os.remove(team_file(self.cfg))
                self.cfg['team']['name'] = 'blue'
                with appears:
                    self.up_with_no_agent(returncode)
                self.assertEqual(read_team(self.cfg)['roles'], {})      # none of the team before, no part of this one
                agents = terminals('')
                self.cao.session_terminals = lambda name: agents
                self.cfg['team']['name'] = 'devloop'
                self.assert_changed_name_is_refused(
                    f"{read_team(self.cfg)['session']} still has {', '.join(f'blue-{role}' for role in runs)}")

    def test_a_start_that_ends_early_with_the_same_name_keeps_the_agents_of_the_record(self):
        self.up()
        before = read_team(self.cfg)['roles']
        self.up_with_no_agent(returncode=1)
        self.assertEqual(read_team(self.cfg)['roles'], before)

    def test_an_agent_that_up_starts_is_kept_at_once_as_one_with_the_role_of_today_and_no_other_is(self):
        def with_new_roles():
            return read_team(self.cfg).get('terminals_with_new_roles')
        self.up()                           # all seven run already: they can be of an older kit
        os.chmod(team_file(self.cfg), 0o600)
        self.assertEqual(with_new_roles(), [])
        with self.assertRaisesRegex(SystemExit, f'FAILED add {REVIEWER}'):
            self.up(DEVELOPER, HARD, REVIEWER)
        self.assertEqual(with_new_roles(), [f'id-{DEVELOPER}', f'id-{HARD}'])
        self.cao.terminal.return_value = {'status': 'idle'}
        for command in (do_status, lambda cfg: do_up(cfg, False)):
            self.running = list(ROLE_ORDER)
            with contextlib.redirect_stdout(io.StringIO()):
                command(self.cfg)
            self.assertEqual(with_new_roles(), [f'id-{DEVELOPER}', f'id-{HARD}'])
        self.up_with_no_agent()             # a new session
        self.assertEqual(with_new_roles(), [f'id-{role}' for role in (CONDUCTOR, DEVELOPER, HARD)])
        self.assertEqual(os.stat(team_file(self.cfg)).st_mode & 0o777, 0o600)

    def test_a_status_beside_up_takes_away_no_agent_that_up_has_just_kept(self):
        """`up` comes just before `status` has the lock on the record, and while it writes: then `up` has to wait."""
        self.cao.terminal.return_value = {'status': 'idle'}
        for role, real, patch in ((DEVELOPER, file_locked, mock.patch('commands.team.file_locked')),
                                  (HARD, write_in_one_step, mock.patch('commands.team.write_in_one_step'))):
            self.running.remove(role)
            up = Thread(target=do_up, args=(self.cfg, True))

            def up_first(*args):
                if not up.ident:            # only `status`, and not `up` itself
                    up.start()
                    up.join(0.5)
                return real(*args)
            with contextlib.redirect_stdout(io.StringIO()), patch as stand_in:
                stand_in.side_effect = up_first
                do_status(self.cfg)
                up.join()
            self.assertIn(f'id-{role}', read_team(self.cfg)['terminals_with_new_roles'])

    def test_when_all_are_gone_the_same_team_name_starts_the_team_and_a_changed_one_is_refused(self):
        self.running = []
        with contextlib.redirect_stdout(io.StringIO()):
            do_status(self.cfg)
        self.cfg['team']['name'] = 'old'
        self.assert_changed_name_is_refused(f'{S} is not closed')
        self.assertEqual(self.started, [])
        self.cfg['team']['name'] = 'devloop'
        self.up_with_no_agent()
        self.assertEqual(self.started[0], f'devloop-{CONDUCTOR}')

    def test_an_agent_that_cao_still_starts_when_the_story_is_opened_has_only_the_entry_of_the_opening(self):
        for up, role in ((lambda: self.up(DEVELOPER), DEVELOPER), (self.up_with_no_agent, CONDUCTOR)):
            os.remove(record_path(self.cfg, S))
            os.remove(Claims(self.cfg).path)
            self.move(S, 'Todo')
            self.while_starting.append(self.open)
            up()
            [entry] = self.entries(role)
            self.assertEqual((entry['session_id'], entry['end']), (f'new-{role}', None))
        self.assertEqual(len(self.entries(DEVELOPER)), 2)       # it was started after the opening

    def test_an_agent_that_has_no_file_yet_gets_its_session_at_the_closing_and_not_the_one_before_it(self):
        self.writes_at_once = False
        self.up(DEVELOPER)
        self.assertEqual([entry['session_id'] for entry in self.entries(DEVELOPER)],
                         ['the-first', {'not_recorded': 'no conversation file fits'}])
        write_claude_code_file(self.cfg, 'later', self.folder / DEVELOPER, self.began[DEVELOPER])
        self.st('block', '--reason', 'HUMAN_DECISION', '--note', 'n')
        self.st('close', '--result', 'abandoned')
        self.assertEqual([entry['session_id'] for entry in self.entries(DEVELOPER)], ['the-first', 'later'])

    def test_the_table_has_a_line_only_for_an_agent_that_was_started_with_other_settings(self):
        self.cfg['team'][DEVELOPER]['effort'] = ''
        self.up()       # writes the record of the team, which the opening reads
        os.remove(record_path(self.cfg, S))
        os.remove(Claims(self.cfg).path)
        self.move(S, 'Todo')
        self.open()
        self.up(DEVELOPER, HARD)
        self.assertNotIn('Settings of', self.st('stats'))
        self.cfg['team'][DEVELOPER].update(provider='codex', model='model-2')
        self.up(DEVELOPER)
        started = self.entries(DEVELOPER)[-1]['start']
        self.assertEqual(self.st('stats').splitlines()[-1],
                         f'Settings of devloop-{DEVELOPER} from {started} on: codex, model-2, model default')

    def test_a_command_that_starts_nothing_writes_nothing(self):
        before = self.record()
        self.up()
        with self.assertRaisesRegex(SystemExit, 'PARTIAL'):
            self.up(DEVELOPER, add_missing=False)
        self.assertEqual(self.record(), before)

    def up_with_chunkhound(self, *gone, meanwhile=(), add_missing=True):
        """How often the index was made, and what `up` printed. While it is made, the session gets the agents
        `meanwhile`."""
        self.cfg['agent_tools'].update(enabled=True, chunkhound={'enabled': True, 'roles': [DEVELOPER]})
        self.running = [role for role in self.running if role not in gone]
        with contextlib.redirect_stdout(io.StringIO()) as out, mock.patch(
                'commands.team.index_clones', side_effect=lambda cfg: self.running.extend(meanwhile)) as index, \
                mock.patch('subprocess.run', side_effect=AssertionError('a program of this machine was started')):
            try:
                do_up(self.cfg, add_missing)
            except SystemExit as stop:
                print(stop)
        return index.call_count, out.getvalue()

    def test_the_index_is_made_before_an_agent_starts_and_then_the_session_is_read_again(self):
        made, printed = self.up_with_chunkhound(DEVELOPER, HARD, meanwhile=[DEVELOPER])
        self.assertEqual((made, list(self.began)), (1, [HARD]))
        made, printed = self.up_with_chunkhound(DEVELOPER, meanwhile=[DEVELOPER])
        self.assertEqual((made, list(self.began), printed.split()[0]), (1, [HARD], 'UP_ALREADY'))
        made, printed = self.up_with_chunkhound(*ROLE_ORDER, meanwhile=[CONDUCTOR], add_missing=False)
        self.assertEqual((made, list(self.began), printed.split()[0]), (1, [HARD], 'PARTIAL'))

    def test_no_index_is_made_where_no_agent_is_started(self):
        made, printed = self.up_with_chunkhound()
        self.assertEqual((made, printed.split()[0]), (0, 'UP_ALREADY'))
        made, printed = self.up_with_chunkhound(DEVELOPER, add_missing=False)
        self.assertEqual((made, printed.split()[0]), (0, 'PARTIAL'))
        self.cfg['team'][DEVELOPER]['workdir'] = '/none'
        made, printed = self.up_with_chunkhound()
        self.assertEqual((made, printed.split()[0]), (0, 'configuration_error:'))

    def test_a_record_without_entries_or_that_cannot_be_read_stays_and_the_agent_starts(self):
        old = {field: value for field, value in self.record().items() if field != 'sessions'}
        for text in (json.dumps(old), '{', '[]'):
            Path(record_path(self.cfg, S)).write_text(text)
            self.up(DEVELOPER)
            self.assertEqual((Path(record_path(self.cfg, S)).read_text(), self.running[-1]), (text, DEVELOPER))



STOPS = {'blue-pr-watch': 'DEVLOOP_WATCH_SESSION=blue-pr-watch services/pr_watch/start.sh stop',
         'blue-paca-receiver': 'DEVLOOP_PACA_RECEIVER_SESSION=blue-paca-receiver services/paca_receiver/start.sh stop'}
COMMANDS = (do_install, lambda cfg: do_up(cfg, False), lambda cfg: do_up(cfg, True), do_status)


class EarlierTeamTest(unittest.TestCase):
    """What the commands say when the settings name another team or session than the record: while something of the
    earlier one runs, and when nothing does."""

    def setUp(self):
        self.kit = Path(self.enterContext(tempfile.TemporaryDirectory()), 'a kit')
        (self.kit / 'state').mkdir(parents=True)
        shutil.copy(ROOT / 'workplace.toml', self.kit)
        (self.kit / 'agents').symlink_to(ROOT / 'agents')
        self.machine, self.agents, self.cao_is_down = Machine(), {}, None    # agents: {session: their names}
        self.record = {'session': 'cao-blue', 'team': {'name': 'blue'}, 'roles': {}}
        cao = mock.Mock(session_terminals=self.session_terminals, terminal=lambda terminal: {'status': 'idle'})
        self.enterContext(mock.patch.dict(os.environ, HOME=str(self.kit), CAO_HOME_DIR=str(self.kit)))
        self.enterContext(mock.patch('commands.team.Cao', return_value=cao))
        self.enterContext(mock.patch('subprocess.run', self.run_program))

    def session_terminals(self, session):
        if self.cao_is_down:
            raise self.cao_is_down
        return [{'id': name, 'agent_profile': name} for name in self.agents.get(session, [])]

    def run_program(self, command, **how):
        if command[1] == 'install':         # the stand-in for cao
            return mock.Mock(returncode=0, stdout='', stderr='')
        return self.machine.answer(command, **how)

    def run_commands(self, local, commands=COMMANDS):
        """What each command says with this workplace.local.toml, each from the same record."""
        (self.kit / 'workplace.local.toml').write_text(f'paca.enabled = false\n{local}')
        cfg, said = load(str(self.kit)), []
        for command in commands:
            Path(team_file(cfg)).write_text(json.dumps(self.record))
            with contextlib.redirect_stdout(io.StringIO()) as out:
                try:
                    command(cfg)
                except SystemExit as end:
                    self.assertEqual(json.loads(Path(team_file(cfg)).read_text()), self.record)
                    out.write(end.code)
            said.append(out.getvalue())
        return said

    def refusal(self, local='team.name = "old"\n'):
        """The two lines with which each command refuses."""
        [said] = set(self.run_commands(local))
        return said.split('\n')

    def assert_all_go_on(self, local='team.name = "old"\n', team='old', session='cao-old'):
        """There all seven run in the session that the settings name."""
        self.agents[session] = [f'{team}-{role}' for role in ROLE_ORDER]
        install, up, add_missing, status = self.run_commands(local)
        self.assertIn(f'INSTALL {team}-filter.md rc=0', install)
        self.assertEqual([said.partition(':')[0] for said in (up, add_missing)], [f'UP_ALREADY {session}'] * 2)
        self.assertEqual(status.splitlines()[0], f'session {session}')

    def runs_in_tmux(self, name, folder, dead=0, command=None):
        """A session with the program that its start.sh starts, or with another command."""
        words = {'blue-pr-watch': 'pr_watch run', 'blue-paca-receiver': 'paca_receiver'}[name]
        self.machine.panes[name] = [(0, '"sleep 60"', folder), (
            dead, command or f"\"env X='' python3 '{self.kit}/bin/devloop' {words}\"", folder)]

    def test_another_session_of_the_same_team_is_refused_while_its_agents_run_in_the_recorded_one(self):
        recorded = self.record['session'] = 'cao-devloop'       # as before the name gave the session
        self.agents = {recorded: ['blue-conductor', 'blue-filter', 'green-filter'], 'cao-blue': ['blue-developer']}
        line, hint = self.refusal('team.name = "blue"\n')
        self.assertEqual(line, f'REFUSED the settings name the session cao-blue, and {recorded} still has '
                               'blue-conductor, blue-filter')
        self.assertEqual(hint, f'hint: nothing was changed. Close {recorded} in CAO between two Stories, or keep it: '
                               f'set cao.session to "{recorded}" in workplace.local.toml')
        self.assert_all_go_on(f'team.name = "blue"\ncao.session = "{recorded}"\n', 'blue', recorded)
        self.agents = {recorded: ['green-filter']}
        self.assert_all_go_on('team.name = "blue"\n', 'blue', 'cao-blue')
        self.cao_is_down = CaoError(0, 'down')
        with self.assertRaises(CaoError):
            self.run_commands('team.name = "blue"\n')
        self.assertEqual(self.machine.questions, 0)         # the name is the same

    def test_each_program_with_the_earlier_name_is_named_with_the_way_to_stop_it(self):
        (self.kit.parent / 'link').symlink_to(self.kit)
        for name, stop in STOPS.items():
            unit = f'systemctl --user disable --now {name}'
            for panes, state, ways in ((True, 'inactive', f'`{stop}`'), (False, 'active', f'`{unit}`'),
                                       (False, 'activating', f'`{unit}`'), (True, 'active', f'`{stop}` and `{unit}`')):
                self.machine = Machine()
                if panes:
                    self.runs_in_tmux(name, self.kit.parent / 'link')
                self.machine.units[f'{name}.service'] = state, self.kit
                line, hint = self.refusal()
                self.assertEqual(line, f'REFUSED team.name was changed, and {name} still runs')
                self.assertIn(f"close the team's session in CAO, stop {name} with {ways}, change team.name, ", hint)
        for name in STOPS:
            self.runs_in_tmux(name, self.kit)
        self.agents = {'cao-blue': ['blue-filter']}
        self.assertEqual(self.refusal()[0], 'REFUSED team.name was changed, and blue-pr-watch still runs; '
                                            'blue-paca-receiver still runs; cao-blue still has blue-filter')
        self.cao_is_down = TimeoutError('timed out')
        self.assertEqual(self.refusal()[0], 'REFUSED team.name was changed, and blue-pr-watch still runs; '
                                            'blue-paca-receiver still runs; the agents in cao-blue could not be '
                                            'checked: timed out')
        self.machine = Machine()
        with self.assertRaises(TimeoutError):
            self.run_commands('team.name = "old"\n')

    def test_a_program_is_named_also_when_the_token_of_cao_cannot_be_read(self):
        self.runs_in_tmux('blue-pr-watch', self.kit)
        with mock.patch('commands.team.Cao', side_effect=OSError('no token')):
            self.assertEqual(self.refusal()[0], 'REFUSED team.name was changed, and blue-pr-watch still runs; '
                                                'the agents in cao-blue could not be checked: no token')
            self.machine = Machine()
            for command in COMMANDS:
                with self.assertRaisesRegex(OSError, '^no token$'):
                    self.run_commands('team.name = "old"\n', [command])

    def test_what_is_no_program_with_the_earlier_name(self):
        both = [*STOPS]
        for name in both:
            for folder, dead, command, state in (
                    (self.kit.parent, 0, None, 'active'), ('/zq7/gone', 0, None, 'active'),     # another kit
                    (self.kit, 1, None, 'inactive'), (self.kit, 0, '"less log.md"', 'failed')):     # it has ended
                self.runs_in_tmux(name, folder, dead, command)
                self.machine.units[f'{name}.service'] = state, folder
                self.assert_all_go_on()
        for name in both:
            self.runs_in_tmux(name, self.kit)
        for watch, receiver in (('my-watch', 'my-receiver'), ('old-pr-watch', 'old-paca-receiver'), both):
            self.assert_all_go_on(f'team.name = "old"\nwatch.name = "{watch}"\npaca_receiver.name = "{receiver}"\n')
        self.assertEqual(self.refusal('team.name = "old"\nwatch.name = "my-watch"\npaca_receiver.name = ""\n')[0],
                         'REFUSED team.name was changed, and blue-paca-receiver still runs')
        self.machine.panes = self.machine.units = None      # the machine has neither tmux nor systemctl
        self.assert_all_go_on()
        self.machine = Machine()
        del self.record['team']             # as an older kit wrote it: only its agents have the earlier name
        self.record['roles'] = {'conductor': {'id': 'c1', 'profile': 'blue-conductor'}}
        self.assert_all_go_on()
        self.assertEqual(self.machine.questions, 0)

    def test_the_command_by_which_a_program_is_known_is_that_of_its_start_sh(self):
        self.assertIn("python3 '$KIT/bin/devloop' $COMMAND\"", (ROOT / 'services' / 'start_in_tmux.sh').read_text())
        for folder in ('pr_watch', 'paca_receiver'):
            self.assertRegex((ROOT / 'services' / folder / 'start.sh').read_text(), f"(?m)^COMMAND='?{folder}\\b")


if __name__ == '__main__':
    unittest.main()
