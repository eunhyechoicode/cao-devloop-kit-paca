"""shared/team/installed_profiles.py: the files that a profile names are there, and `devloop team up` stops when one is
gone; and what `devloop team` does while agents run that were started with other profiles. The kit is a copy in a folder
with a space, and `cao` a stand-in with a home of its own: no real CAO is asked."""
import contextlib
import fcntl
import io
import json
import os
import re
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from shared.kit_folder import KIT_FOLDER as ROOT
from commands.team import do_install, main
from setup.update.toml_text import toml_text
from shared.cao.api import CaoError
from shared.settings import load
from shared.team.installed_profiles import file_that_is_gone, files_named, installed_profile
from shared.team.roles import ROLE_ORDER

FOLDERS = 'agents|bin|commands|docs|services|setup|shared|tests'
KIT = '/srv/a kit'


def old_profile(role):
    return f"devloop_{role.replace('-', '_')}"


def new_profile(role):
    return f'devloop-{role}'


class FilesNamedTest(unittest.TestCase):
    def test_each_file_that_the_profiles_and_the_playbooks_name_is_there(self):
        """A path without KIT/ is one of the kit when it begins with a folder of the kit: a clone, the board, GitHub and
        the examples of a report have others."""
        found = set()
        for text in [*ROOT.glob('agents/profiles/*'), *ROOT.glob('agents/playbooks/*')]:
            whole = re.sub(rf'(?<![\w/.-])(?=(?:{FOLDERS})/)', 'KIT/', text.read_text(encoding='utf-8'))
            names = files_named(whole, str(ROOT))
            self.assertEqual([name for name in names if not (ROOT / name).exists()], [], text.name)
            found.update(names)
        self.assertLessEqual({'bin/devloop', 'agents/playbooks/filter.md', 'agents/analyst/story-format.md',
                              'commands/story.py', 'docs/github-app.md'}, found)

    def test_what_is_a_file_of_the_kit(self):
        for text, names in (
                (f'    command: {KIT}/bin/paca_mcp.py\n    args: []', ['bin/paca_mcp.py']),
                (f'    command: python3\n    args: [{KIT}/bin/a.py, "{KIT}/b.json"]', ['bin/a.py', 'b.json']),
                ('**Read `KIT/playbooks/conductor.md` now**', ['playbooks/conductor.md']),
                ('(KIT/a.md), **KIT/b.md**: [c](KIT/c.md#d). KIT/bin/e. Or KIT/f.md?',
                 ['a.md', 'b.md', 'c.md', 'bin/e', 'f.md']),
                (f'Kit: `{KIT}` (`KIT`), {KIT}/, KIT/ KIT/docs/ KIT/state KIT/state/team.json', []),
                ('KIT/a/<KEY>.md KIT/a/{{NAME}}.md KIT/$NAME KIT/[name].md KIT/a/*.md KIT/a/* KIT/a/**', []),
                (f'{KIT}-2/a.md /other{KIT}/a.md MYKIT/a.md work/KIT/a.md', [])):
            self.assertEqual(files_named(text, KIT), names, text)
        for kit in ('/srv/My KIT/kit', '/devloop'):     # the folder has KIT/ in it, or is the end of another path
            self.assertEqual(files_named(f'`{kit}` KIT/bin/devloop {kit}/bin/devloop', kit), ['bin/devloop'] * 2, kit)


class InstalledProfilesTest(unittest.TestCase):
    def setUp(self):
        tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, tmp)
        self.kit, self.calls, self.store = tmp / 'a kit', tmp / 'calls', tmp / 'agent-store'
        for folder in ('agents', 'bin'):
            shutil.copytree(ROOT / folder, self.kit / folder)
        shutil.copy(ROOT / 'workplace.toml', self.kit)
        self.store.mkdir()
        (tmp / 'cao').write_text('#!/bin/sh\necho "$1" >> "$CAO_HOME_DIR/calls"\n'
                                 'cp "$2" "$CAO_HOME_DIR/agent-store/"\n')
        for name in ('tmux', 'systemctl'):      # neither knows a program of this kit
            (tmp / name).write_text('#!/bin/sh\nexit 1\n')
        for name in ('cao', 'tmux', 'systemctl'):
            (tmp / name).chmod(0o755)
        # HOME too, and the tests write to self.store: also code that is wrong must not reach this machine's profiles.
        patch = mock.patch.dict(os.environ, {'CAO_HOME_DIR': str(tmp), 'HOME': str(tmp), 'DEVLOOP_KIT': str(self.kit),
                                             'PATH': f"{tmp}:{os.environ['PATH']}"})
        patch.start()
        self.addCleanup(patch.stop)

    def install(self, board, name='devloop'):
        (self.kit / 'workplace.local.toml').write_text(toml_text({'paca': {'enabled': board}, 'team': {'name': name}}))
        with contextlib.redirect_stdout(io.StringIO()) as out:
            do_install(load())
        return out.getvalue()

    def team(self, *argv):
        """What the command prints, or the line with which it ends."""
        with mock.patch.object(sys, 'argv', ['devloop team', *argv]), \
                contextlib.redirect_stdout(io.StringIO()) as out:
            try:
                main()
            except SystemExit as end:
                return end.code
        return out.getvalue()

    def record(self, name):
        """The team that `up` wrote down, with this name for the profile of each agent."""
        roles = {str(role): {'id': f't{n}', 'profile': name(role)} for n, role in enumerate(ROLE_ORDER)}
        (self.kit / 'state' / 'stories').mkdir(parents=True, exist_ok=True)
        (self.kit / 'state' / 'team.json').write_text(json.dumps({'session': 'cao-devloop', 'roles': roles}))
        return [{'id': agent['id'], 'agent_profile': agent['profile']} for agent in roles.values()]

    def gone(self, role, path, name='devloop'):
        return (f'the installed profile of {name}-{role} names {path}, which is not in the kit: '
                'run bin/devloop team install')

    def test_the_home_of_cao(self):
        self.assertEqual(installed_profile('x'), str(self.store / 'x.md'))
        with mock.patch.dict(os.environ, {'CAO_HOME_DIR': ' ', 'HOME': '/srv/dana'}):
            self.assertEqual(installed_profile('x'), '/srv/dana/.aws/cli-agent-orchestrator/agent-store/x.md')

    def test_all_seven_are_read_and_pass_after_an_install(self):
        self.assertEqual(file_that_is_gone(load(), ROLE_ORDER), '')     # none is installed
        for board, name in ((True, 'devloop'), (False, 'devloop'), (False, 'old')):
            self.install(board, name)
            self.assertEqual(file_that_is_gone(load(), ROLE_ORDER), '')
            for role in ROLE_ORDER:
                profile = self.store / f'{name}-{role}.md'
                fresh = profile.read_text()
                self.assertIn(f'\nname: {name}-{role}\n', fresh)
                profile.write_text(f'{fresh}\nSee KIT/docs/gone.md.')
                self.assertEqual(file_that_is_gone(load(), ROLE_ORDER), self.gone(role, 'docs/gone.md', name))
                profile.write_text(fresh)

    def test_a_conductor_from_before_the_launcher_is_found_with_the_board_off_too(self):
        self.install(True)
        profile = self.store / 'devloop-conductor.md'
        fresh = profile.read_text()
        old = fresh.replace('/bin/devloop\n    args: [paca_mcp]', '/bin/paca_mcp.py\n    args: []')
        self.assertNotEqual(old, fresh)
        profile.write_text(old)
        (self.kit / 'workplace.local.toml').write_text('')
        self.assertEqual(file_that_is_gone(load(), ROLE_ORDER), self.gone('conductor', 'bin/paca_mcp.py'))

    def test_team_up_stops_before_anything_else(self):
        self.install(False)
        profile = self.store / 'devloop-conductor.md'
        profile.write_text(profile.read_text().replace('KIT/agents/playbooks/', 'KIT/playbooks/'))
        self.calls.unlink()
        running = [{'id': name, 'agent_profile': name} for name in map(new_profile, ROLE_ORDER)]
        with mock.patch('commands.team.Cao') as cao:
            for more in ([], ['--add-missing']):
                with mock.patch.object(sys, 'argv', ['devloop team', 'up', *more]), \
                        self.assertRaises(SystemExit) as end:
                    main()
                self.assertEqual(end.exception.code,
                                 f"OLD_PROFILE {self.gone('conductor', 'playbooks/conductor.md')}")
            self.assertEqual((cao.mock_calls, self.calls.exists(), (self.kit / 'state').exists()), ([], False, False))
            self.install(False)
            cao.return_value.session_terminals.return_value = running
            with mock.patch.object(sys, 'argv', ['devloop team', 'up']), \
                    contextlib.redirect_stdout(io.StringIO()) as out:
                main()
            self.assertTrue(out.getvalue().startswith('UP_ALREADY '))

    def test_team_up_starts_nothing_with_a_profile_from_before_the_roles_changed(self):
        self.install(False)
        self.calls.unlink()
        for role in ROLE_ORDER:
            profile = self.store / f'devloop-{role}.md'
            fresh = profile.read_text()
            for old in (f'devloop-{role}', *([role.replace('-', '_')] if '-' in role else [])):
                profile.write_text(fresh.replace(f'(role `{role}`)', f'(role `{old}`)'))
                with mock.patch('commands.team.Cao') as cao:
                    for more in ([], ['--add-missing']):
                        self.assertEqual(self.team('up', *more), "OLD_PROFILE the team's profiles are from before the "
                                         'roles changed: close its session in CAO, then run bin/devloop team install '
                                         'and bin/devloop team up')
                self.assertEqual((cao.mock_calls, self.calls.exists(), (self.kit / 'state').exists()),
                                 ([], False, False))
            profile.write_text(fresh)

    def test_beside_agents_with_other_profiles_nothing_is_started_and_the_record_stays(self):
        self.install(False)
        file, old = self.kit / 'state' / 'team.json', self.record(old_profile)
        before = file.read_bytes()
        self.calls.unlink()
        with mock.patch('commands.team.Cao') as cao:
            cao.return_value.session_terminals.return_value = old[-1:]       # one of them is enough
            for argv in (['up'], ['up', '--add-missing'], ['status']):
                self.assertEqual(self.team(*argv), 'OLD_SESSION the team runs with other profiles than the settings '
                                 'name: close its session in CAO, then run bin/devloop team install and bin/devloop '
                                 'team up')
            self.assertEqual((file.read_bytes(), self.calls.exists(), {call[0] for call in cao.mock_calls}),
                             (before, False, {'', '().session_terminals'}))
            for lost in ('', '{"session": "cao-devloop", "roles": {}}'):    # the record does not know the agent
                file.write_text(lost)
                for argv in (['up'], ['up', '--add-missing'], ['status']):
                    self.assertIn('OLD_SESSION', self.team(*argv))
                self.assertEqual(file.read_text(), lost)
            file.write_bytes(before)
            cao.return_value.session_terminals.return_value = [         # that session is closed, a new one is there
                {'id': f'new{n}', 'agent_profile': new_profile(role)} for n, role in enumerate(ROLE_ORDER)]
            self.assertTrue(self.team('up').startswith('UP_ALREADY '))
        now = json.loads(file.read_text())['roles']
        self.assertEqual({agent['profile'] for agent in now.values()}, set(map(new_profile, ROLE_ORDER)))

    def test_when_the_settings_name_another_session_than_the_record(self):
        """There an old name counts, and in the recorded one only an agent of the record: another kit can be there."""
        (self.kit / 'workplace.local.toml').write_text('[paca]\nenabled = false\n[cao]\nsession = "mine"\n')
        with mock.patch('commands.team.Cao') as cao:
            for name, session, terminal, said in ((new_profile, 'cao-mine', 'unknown', 'OLD_SESSION '),
                                                  (old_profile, 'cao-devloop', 't0', 'OLD_SESSION '),
                                                  (new_profile, 'cao-devloop', 'unknown', 'session cao-mine\n')):
                self.record(name)       # in cao-devloop
                there = {session: [{'id': terminal, 'agent_profile': old_profile(ROLE_ORDER[0])}]}
                cao.return_value.session_terminals.side_effect = lambda asked: there.get(asked, [])
                self.assertEqual(self.team('status')[:len(said)], said)

    def test_an_install_names_the_profiles_of_this_kit_that_it_no_longer_uses_and_deletes_none(self):
        self.assertNotIn('NOT_USED', self.install(False))
        (self.kit.parent / 'link').symlink_to(self.kit)
        for name, kit in (('devloop_filter', self.kit), ('devloop_filter_hard', self.kit.parent / 'link'),
                          ('devloop_developer', self.kit.parent / 'another kit'),
                          ('acme-filter', self.kit.parent / 'another kit')):
            (self.store / f'{name}.md').write_text(f'Kit:\n`{kit}` (`KIT`).')
        *_, first, second, hint = self.install(False).splitlines()
        self.assertEqual([first, second], ['NOT_USED devloop_filter', 'NOT_USED devloop_filter_hard'])
        self.assertIn('nothing was deleted', hint)
        self.assertEqual(len(list(self.store.iterdir())), 7 + 4)
        said = self.install(False, 'old').splitlines()
        self.assertEqual([line for line in said if line.startswith('NOT_USED')],
                         [f'NOT_USED {name}' for name in sorted([*map(new_profile, ROLE_ORDER), 'devloop_filter',
                                                                 'devloop_filter_hard'])])
        self.assertEqual(len(list(self.store.iterdir())), 7 + 7 + 4)

    def test_a_profile_of_another_kit_is_not_replaced(self):
        other = self.store / 'devloop-filter.md'
        other.write_text('Kit: `/srv/another kit` (`KIT`).')
        line, hint = self.team('install').split('\n')
        self.assertEqual(line, "REFUSED another kit's profiles have these names: devloop-filter")
        self.assertTrue(hint.startswith(f'hint: {other} names the folder of its kit. Give the team here another '
                                        'team.name in workplace.local.toml. Or, when '), hint)
        self.assertEqual(([*self.store.iterdir()], self.calls.exists()), ([other], False))
        self.assertIn('INSTALL old-filter.md rc=0', self.install(False, 'old'))     # the two ways that the hint names
        self.assertIn('another kit', other.read_text())
        other.unlink()
        self.assertIn('INSTALL devloop-filter.md rc=0', self.install(False))

    def test_an_install_names_an_old_pr_watch_that_still_runs(self):
        self.assertNotIn('OLD_PROGRAM', self.install(False))
        (self.kit / 'state' / 'watch').mkdir(parents=True)
        with open(self.kit / 'state' / 'watch' / 'watch.lock', 'w') as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            self.assertRegex(self.install(False), '\nOLD_PROGRAM devloop-watch, .*\n$')

    def test_with_an_open_story_no_other_profiles_are_installed(self):
        self.record(new_profile)
        (self.kit / 'state' / 'stories' / 'K-1.json').write_text('{"state": "tasks"}')
        self.install(False)                     # the profiles that the team runs with: as ever
        self.record(old_profile)
        self.calls.unlink()
        self.assertEqual(self.team('install'), 'REFUSED K-1 is not closed: run this command between two Stories\nhint: '
                                               'close it first, with the kit and the settings from before the update')
        (self.kit / 'state' / 'team.json').write_text('')
        self.assertEqual(self.team('install'), 'REFUSED K-1 is not closed, and state/team.json names no agent\nhint: '
                         'run bin/devloop team status first; when all seven are GONE there, bin/devloop team up. '
                         "When one of them stops, do what README.md says under 'If a Story is still open'")
        self.assertFalse(self.calls.exists())
        with mock.patch('commands.team.Cao') as cao:        # one agent is found, so the record names it
            cao.return_value.session_terminals.return_value = [
                {'id': 't0', 'agent_profile': new_profile(ROLE_ORDER[0])}]
            cao.return_value.terminal.return_value = {'status': 'idle'}
            self.team('status')
        self.assertIn('INSTALL ', self.team('install'))

    def test_a_changed_team_name_is_refused_while_a_story_is_open_or_the_team_runs(self):
        self.install(False)
        file, agents, story = self.kit / 'state' / 'team.json', self.record(new_profile), 'K-1 is not closed'
        before, record = file.read_bytes(), self.kit / 'state' / 'stories' / 'K-1.json'
        (self.kit / 'workplace.local.toml').write_text('[paca]\nenabled = false\n[team]\nname = "old"\n')
        self.calls.unlink()
        two, run = agents[1:3], 'cao-devloop still has devloop-developer, devloop-developer-hard'
        with mock.patch('commands.team.Cao') as cao:
            stale = [{'id': 'not in the record', 'agent_profile': 'devloop-developer'}]
            for state, running, why in (('tasks', [], story), ('merged', two, run), ('tasks', two, f'{story}; {run}'),
                                        ('merged', stale, 'cao-devloop still has devloop-developer')):
                record.write_text(json.dumps({'state': state}))
                there = {'cao-devloop': running, 'cao-old': []}     # the settings name the second one by now
                cao.return_value.session_terminals.side_effect = lambda session: there[session]
                for argv in (['install'], ['up'], ['up', '--add-missing'], ['status']):
                    line, hint = self.team(*argv).split('\n')
                    self.assertEqual(line, f'REFUSED team.name was changed, and {why}')
                    self.assertRegex(hint, "close the team's session in CAO, change team.name, run setup/clones.sh, run "
                                           'bin/devloop team install, run bin/devloop team up$')
            self.assertEqual((file.read_bytes(), self.calls.exists(), {call[0] for call in cao.mock_calls}),
                             (before, False, {'', '().session_terminals'}))
            cao.return_value.session_terminals.side_effect = CaoError(0, 'refused')
            for argv in (['install'], ['up']):
                with self.assertRaises(CaoError):       # no Story is open: it does not go on
                    self.team(*argv)
            record.write_text('{"state": "tasks"}')
            for error, said in ((CaoError(0, 'refused'), 'cao 0: refused'), (TimeoutError('timed out'), 'timed out')):
                cao.return_value.session_terminals.side_effect = error
                for argv in (['install'], ['up']):
                    line, hint = self.team(*argv).split('\n')
                    self.assertEqual(line, f'REFUSED team.name was changed, and {story}; the agents in cao-devloop '
                                           f'could not be checked: {said}')
                    self.assertIn("close the team's session in CAO, change team.name, run ", hint)
            cao.side_effect = OSError('no token')
            self.assertIn(f'{story}; the agents in cao-devloop could not be checked: no token\n', self.team('install'))
            record.write_text('{"state": "merged"}')
            cao.side_effect, cao.return_value.session_terminals.side_effect = None, lambda session: there[session]
            lacks_one = json.loads(before) | {'team': {'name': 'devloop'}}
            del lacks_one['roles']['developer']
            file.write_text(json.dumps(lacks_one))
            for argv in (['install'], ['up'], ['up', '--add-missing']):
                self.assertIn('cao-devloop still has devloop-developer\n', self.team(*argv))
            there['cao-devloop'] = []
            self.assertIn('INSTALL old-filter.md rc=0', self.team('install'))
            there['cao-old'] = [{'id': f'new{n}', 'agent_profile': f'old-{role}'} for n, role in enumerate(ROLE_ORDER)]
            self.assertTrue(self.team('up').startswith('UP_ALREADY '))


if __name__ == '__main__':
    unittest.main()
