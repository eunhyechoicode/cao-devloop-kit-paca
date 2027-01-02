"""`devloop workplace convert`: the JSON file of an older kit becomes TOML, and each agent gets its new name;
and what `names` and `check` print. Each value here is made up."""
import copy
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import tomllib
import unittest
from pathlib import Path
from unittest import mock

from setup.update.convert_settings import convert
from setup.update.toml_text import by_path, toml_text
from shared.kit_folder import KIT_FOLDER as ROOT
from shared.settings import toml_name
from shared.team.roles import TeamRole
from tests.helpers.chunkhound import KEY
from tests.helpers.old_kit import WITH_DEVLOOP, WITH_UNDERSCORE, with_old_names

OLD, NEW, BACKUP = 'workplace.local.json', 'workplace.local.toml', 'workplace.local.json.old'
TEAM, CLEARING = 'state/team.json', 'state/clearing.json'
AGENTS = {'session': 'cao-devloop', 'roles': {role: {'id': f't{n}'} for n, role in enumerate(TeamRole)}}
MADE_UP = {
    '_note': 'Grüße 😀\n"quoted" \\ back\tslash', '_about': 'v0',
    '_my "note" für a.b': {'c d': 'v1', 'e.f': {'g': 'v2'}}, '_my "note" für a': 'v3',
    'paca': {'enabled': False, 'task_prefix': 'KLMN', 'members': {'filter': '4a4a4a4a'},
             'url': 'https://paca.example.org/#x'},
    'agent_tools': {'semble': {'roles': ['developer_hard', 'filter_hard']}, 'agentsview': {}},
    'watch': {'notify_command': "tee '~/x'  # y", 'interval_seconds': 4711},
    'merge_policy': {'approvers': []},
    'team': {'reviewer': {'profile': 'zq7-own', 'label': 'devloop_reviewer'}, 'filter': {'profile': 'devloop-filter'}},
    'repo': 'acme/app', 'owner_login': '', 'paused': True,
}
CONVERTED = {**MADE_UP, 'team': {'reviewer': {'label': 'devloop_reviewer'}, 'filter': {}},
             'agent_tools': {'semble': {'roles': ['developer-hard', 'filter-hard']}, 'agentsview': {}}}
# What a person has put into the file of an older kit, beside its example.
OF_ONES_OWN = '''
[clones]
conductor = "~/work/devloop/conductor"
developer = "~/work/devloop/developer"
developer-hard = "~/work/devloop/developer-hard"
reviewer = "~/work/devloop/reviewer"
reviewer-hard = "~/work/devloop/reviewer-hard"
filter = "~/work/devloop/filter"
filter-hard = "~/work/devloop/filter-hard"

[team.reviewer-hard]  # as developer_hard has it
workdir = "{clones.reviewer-hard}/{team.filter.workdir}/zq7"

[agent_tools.semble]
roles = [
  "developer",  # only the "devloop-developer" and
  'filter-hard',
]
'''


class ConvertTest(unittest.TestCase):
    def setUp(self):
        self.kit = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.kit)
        for name in ('workplace.toml', 'workplace.local.example.toml'):
            shutil.copy(ROOT / name, self.kit)
        (self.kit / 'state' / 'stories').mkdir(parents=True)
        self.old(MADE_UP)
        (self.kit / OLD).chmod(0o640)

    def old(self, settings):
        self.settings = settings
        (self.kit / OLD).write_text(json.dumps(settings))

    def files(self):
        return {str(path.relative_to(self.kit)): (
                    path.lstat().st_mode & 0o777, path.lstat().st_mtime_ns,
                    os.readlink(path) if path.is_symlink() else path.read_bytes())
                for path in self.kit.rglob('*') if path.is_symlink() or path.is_file()}

    def run_it(self, command, code):
        done = subprocess.run([sys.executable, ROOT / 'bin' / 'devloop', 'workplace', command], text=True,
                              capture_output=True, env=dict(os.environ, DEVLOOP_KIT=str(self.kit)))
        said = done.stdout + done.stderr
        self.assertEqual(done.returncode, code, said)
        return said

    def convert(self, code=0):
        """What the command says. It holds none of the values; true and false are words of its own."""
        said = self.run_it('convert', code)
        for value in by_path(self.settings).values():
            for word in value if isinstance(value, list) else [value]:
                if word not in ('', None, True, False, {}):
                    self.assertNotIn(str(word), said)
        return said

    def refused(self, *words):
        """It refuses with these words, and every file is as it was."""
        before, said = self.files(), self.convert(1)
        self.assertEqual((said[:8], self.files()), ('REFUSED ', before))
        for word in words:
            self.assertIn(word, said)

    def test_every_value_is_kept_and_a_second_run_changes_nothing(self):
        (self.kit / TEAM).write_text(with_old_names(json.dumps(AGENTS), WITH_UNDERSCORE))
        before, said = self.files(), self.convert()
        after = self.files()
        del before[TEAM]
        self.assertEqual(json.loads(after.pop(TEAM)[2]), AGENTS)
        self.assertEqual(json.dumps(tomllib.loads(after[NEW][2].decode()), sort_keys=True),
                         json.dumps(CONVERTED, sort_keys=True))
        self.assertEqual((after.pop(NEW)[0], after.pop(BACKUP)), (0o600, before.pop(OLD)))
        self.assertEqual(after, before)
        converted, *removed, _ = said.splitlines()
        self.assertEqual(converted.removeprefix('CONVERTED ').split(', '),
                         [toml_name(path) for path in by_path(CONVERTED)])
        self.assertEqual(removed, ["REMOVED team.reviewer.profile -> nothing in its place; the agent's name in CAO "
                                   'will be devloop-reviewer', 'REMOVED team.filter.profile -> nothing in its place'])
        self.assertIn('task_prefix = "KLMN"  # one to ten capital letters and digits\n', (self.kit / NEW).read_text())
        after = self.files()
        self.assertEqual(self.convert()[:8], 'ALREADY ')
        self.assertEqual(self.files(), after)

    def test_what_it_refuses(self):
        record = self.kit / 'state' / 'stories' / 'K-1.json'
        for text in ('{"state": "tasks"}', '{"state": '):       # an open Story, and a record that cannot be read
            record.write_text(text)
            self.refused('K-1 is not closed')
        record.write_text('{"state": "merged"}')
        for take in (Path.touch, lambda path: path.symlink_to('nothing')):
            take(self.kit / BACKUP)
            self.refused(BACKUP)
            (self.kit / BACKUP).unlink()
        self.old({'paca': {'url': None, 'web_url': 'x://y'}, 'team': {'filter': {'effort': None}},
                  'limits': [{'z9': 8}]})
        self.refused(': paca.url, team.filter.effort, limits\n', 'take the key out', '"effort": ""')
        for both in (['filter', 'devloop-filter'], ['devloop-filter', 'filter']):
            for table, *values in (('clones', '/zq7', None), ('clones', None, '/zq7'), ('team', {'label': 'zq7'}, {})):
                self.old({table: dict(zip(both, values))})
                self.refused(f': {table}.devloop-filter and {table}.filter\n')
        for both in (['filter_hard', 'devloop-filter-hard'], ['devloop-filter-hard', 'filter_hard']):   # both are old
            self.old({'team': dict(zip(both, ({'model': 'zq7'}, {'label': 'zq7'})))})
            self.refused(*(f'team.{old} and team.filter-hard' for old in both))
        self.old({'repo': 'acme\x7fapp'})
        self.refused('unusual characters')
        self.old({'repo': 'acme/app'})
        (self.kit / OLD).write_text('{"repo": "acme/app"')
        self.refused('line 1, column 20')
        (self.kit / OLD).unlink()
        self.refused('workplace.local.example.toml')

    def with_toml(self, change=lambda text: text, names=WITH_UNDERSCORE):
        """The kit has a workplace.local.toml and a team already, and both have the old names of the agents."""
        (self.kit / OLD).unlink(missing_ok=True)
        text = (ROOT / 'workplace.local.example.toml').read_text()
        text = re.sub('= "(the id of .*)?"', '= "zq7"', text) + OF_ONES_OWN
        (self.kit / NEW).write_text(change(with_old_names(text, names)))
        (self.kit / NEW).chmod(0o640)
        (self.kit / TEAM).write_text(with_old_names(json.dumps(AGENTS), names))
        self.settings = {'a value': 'zq7'}
        return text

    def test_the_agents_get_their_new_names_and_nothing_else_changes(self):
        for names, renamed, lines in (
                (WITH_UNDERSCORE, 3 * 3 + 3, (
                    'RENAMED clones.developer_hard -> clones.developer-hard',
                    'RENAMED team.reviewer_hard.workdir: reviewer_hard -> reviewer-hard',
                    'RENAMED agent_tools.semble.roles: filter_hard -> filter-hard',
                    "REMOVED team.reviewer_hard.profile -> nothing in its place; the agent's name in CAO will be "
                    'devloop-reviewer-hard')),
                (WITH_DEVLOOP, 3 * 7 + 5, (
                    'RENAMED clones.devloop-developer-hard -> clones.developer-hard',
                    'RENAMED team.devloop-reviewer-hard.workdir: devloop-filter -> filter',
                    'RENAMED agent_tools.semble.roles: devloop-developer -> developer',
                    'REMOVED team.devloop-reviewer-hard.profile -> nothing in its place'))):
            with self.subTest(names):
                self.setUp()
                self.assert_new_names(names, renamed, lines)

    def assert_new_names(self, names, renamed, lines):
        text = self.with_toml(names=names)
        (self.kit / TEAM).chmod(0o600)
        (self.kit / f'{TEAM}.tmp').write_text('not of the kit')
        before, said = self.files(), self.convert()
        after = self.files()
        self.assertEqual((after.pop(NEW)[::2], after.pop(f'{NEW}.old')), ((0o600, text.encode()), before.pop(NEW)))
        self.assertEqual(after[TEAM][0], before.pop(TEAM)[0])
        self.assertEqual(json.loads(after.pop(TEAM)[2]), AGENTS)
        self.assertEqual(after, before)
        for line in lines:
            self.assertIn(f'{line}\n', said)
        self.assertEqual((said.count('RENAMED '), said.count('\n')), (renamed, renamed + 2))
        after = self.files()
        self.assertEqual(self.convert()[:8], 'ALREADY ')
        self.assertEqual(self.files(), after)
        self.run_it('show', 0)

    def test_a_profile_goes_and_the_name_that_an_agent_will_have_instead_is_told(self):
        """Of the two agents only the second one had a name of its own."""
        (self.kit / OLD).unlink()
        for name, head in (('devloop', ''), ('acme', '[team]\nname = "acme"\n\n')):
            new = f'{head}[team.filter]  # mine\nlabel = "zq7"\n# above\n\n[team.reviewer]\neffort = "low"\n'
            old = new.replace('label', f'profile = "{name}-filter"  # one\nlabel').replace(
                'effort', "  profile='zq7-b'\neffort")
            (self.kit / NEW).write_text(old)
            self.settings = {'a value': 'zq7'}
            self.assertIn(' team.<role>.profile is from an older kit: ', self.run_it('show', 1))
            self.assertEqual(self.convert(), 'REMOVED team.filter.profile -> nothing in its place\n'
                             "REMOVED team.reviewer.profile -> nothing in its place; the agent's name in CAO will be "
                             f'{name}-reviewer\nKEPT the old file as {NEW}.old\n')
            self.assertEqual([(self.kit / file).read_text() for file in (NEW, f'{NEW}.old')], [new, old])
            (self.kit / f'{NEW}.old').unlink()

    def test_when_the_agents_get_no_new_names(self):
        self.with_toml()
        record = self.kit / 'state' / 'stories' / 'K-1.json'
        record.write_text('{"state": "tasks"}')
        self.refused('K-1 is not closed', 'hint: close it first, with the kit and the settings from before the update')
        record.unlink()
        (self.kit / f'{NEW}.old').symlink_to('nothing')
        self.refused(f'{NEW}.old is there already')
        (self.kit / f'{NEW}.old').unlink()
        for change in (lambda text: text + '[team.reviewer-hard]\nlabel = "zq7"\n',         # both names
                       lambda text: text.replace('\nfilter_hard = ', '\n"filter_hard" = '),
                       lambda text: text.replace('\nfilter_hard = ', '\nfilter-hard = 1\n"filter_hard" = '),
                       lambda text: text.replace('\nprofile = ', '\n"profile" = '),
                       lambda text: 'team.filter_hard = { label = "zq7" }\n' + text.replace('[team]\nname = ', '# ')):
            self.with_toml(change)
            self.refused('Change them by hand:\n', 'clones.filter_hard -> clones.filter-hard\n',
                         '\nteam.reviewer_hard.profile -> nothing in its place')
        self.with_toml()
        (self.kit / TEAM).write_text('{"session": "a record that has no roles"}')
        before, _ = self.files(), self.convert(1)
        self.assertEqual(self.files(), before)

    def test_the_last_clearing_gets_the_new_names_of_the_roles_and_keeps_all_else(self):
        """From each kind of settings, also from those that an earlier conversion has brought over already."""
        sessions = {role: {'step': 'cleared', 'at': f'zq{n}'} for n, role in enumerate(TeamRole)}
        mark = {'by': 'devloop-filter', 'at': 'zq8'}
        clearings = (
            {'clearing': {'id': 'a1', 'story': 'K-1', 'state': 'cleared', 'sessions': sessions, 'cleared': '7/7'}},
            {'clearing': {'state': 'failed', 'sessions': {'developer': sessions['developer']}, 'role': 'filter-hard',
                          'why': 'devloop-filter-hard: Grüße'}, 'skip': mark},
            {'clearing': {'state': 'failed', 'sessions': {}, 'role': 'developer-hard', 'why': 'zq9'}},
            {'clearing': {'id': '-', 'state': 'skipped', 'cleared': '0/7'}}, {'skip': mark}, {})
        for names in (WITH_DEVLOOP, WITH_UNDERSCORE):
            for clearing_file in clearings:
                old = copy.deepcopy(clearing_file)
                clearing = old.get('clearing', {})
                if 'sessions' in clearing:
                    clearing['sessions'] = {names.get(role, role): s for role, s in clearing['sessions'].items()}
                if 'role' in clearing:
                    clearing['role'] = names[clearing['role']]
                for settings in ('JSON', 'TOML', 'converted before'):
                    with self.subTest(settings, old=old):
                        self.setUp()
                        if settings != 'JSON':
                            self.with_toml(names=names)
                        if settings == 'converted before':
                            self.convert()
                        (self.kit / CLEARING).write_text(json.dumps(old))
                        before, said = self.files(), self.convert()
                        after = self.files()
                        self.assertEqual(json.loads(after[CLEARING][2]), clearing_file)
                        if old == clearing_file:
                            self.assertEqual(after[CLEARING], before[CLEARING])
                        if settings == 'converted before':
                            self.assertEqual(said.split()[0], 'ALREADY' if old == clearing_file else 'RENAMED')
                            self.assertEqual({name for name in after if after[name] != before.get(name)},
                                             set() if old == clearing_file else {CLEARING, 'state/.clearing.lock'})
                        after = self.files()
                        self.assertEqual((self.convert()[:8], self.files()), ('ALREADY ', after))

    def test_it_refuses_while_a_clearing_runs_or_a_story_is_open_also_when_all_is_up_to_date(self):
        record = self.kit / 'state' / 'stories' / 'K-1.json'
        for settings in (lambda: None, self.with_toml, self.convert):
            settings()
            for state in ('asked', 'saved', 'clearing'):
                (self.kit / CLEARING).write_text(json.dumps({'clearing': {
                    'story': 'K-2', 'state': state, 'sessions': {'devloop-conductor': {}}}}))
                self.refused('the clearing before K-2 is not over', 'hint: let that Story start and close it first')
            (self.kit / CLEARING).unlink()
            record.write_text('{"state": "tasks"}')
            self.refused('K-1 is not closed')
            record.unlink()

    def test_a_file_with_the_name_of_a_temporary_one_stays_as_it_is(self):
        there, before = self.kit / f'{NEW}.tmp', self.files()[OLD]
        for take in (lambda: there.write_text('x'), lambda: there.symlink_to(OLD)):
            take()
            occupied = self.files()[there.name]
            self.convert()
            after = self.files()
            self.assertEqual((after[NEW][0], after[BACKUP], after[there.name]), (0o600, before, occupied))
            self.assertEqual(tomllib.loads(after[NEW][2].decode()), CONVERTED)
            for path in (there, self.kit / NEW):
                path.unlink()
            (self.kit / BACKUP).rename(self.kit / OLD)
        before = self.files()
        with mock.patch('os.replace', side_effect=OSError), self.assertRaises(OSError):
            convert(self.kit)
        self.assertEqual(self.files(), before)      # its own temporary file is gone

    def test_a_kit_without_the_toml_files_is_told_to_get_them(self):
        (self.kit / 'workplace.json').write_text('{}')
        (self.kit / 'workplace.toml').unlink()
        for command in ('convert', 'show'):
            self.assertRegex(self.run_it(command, 1), '^configuration_error: .*\n.* workplace.toml and .* convert`\n$')

    def test_a_value_of_ones_own_in_the_old_shared_file_is_not_lost(self):
        # The last workplace.json had these settings, but for those that came later and those that are gone.
        shared = tomllib.loads(with_old_names((ROOT / 'workplace.toml').read_text(), WITH_UNDERSCORE))
        del shared['limits']['hard_lane_after_fixes'], shared['paca_receiver']['read_error_limit']
        del shared['paca_receiver']['name'], shared['watch']['name'], shared['conversation_folders']
        del shared['model_prices'], shared['paca']['custom_fields'], shared['paca']['time_logging']
        del shared['full_test_commands'], shared['team']['name'], shared['clones_folder']
        del shared['watch']['notify_webhook_file'], shared['watch']['remind_seconds']
        del shared['watch']['idle_team_seconds'], shared['watch']['no_progress_seconds']
        shared['cao'].update(session='devloop', group=['devloop'])      # empty now: they follow from the team's name
        shared['paca']['version'] = 'v0.24.0'
        for job in ('developer', 'reviewer', 'filter'):
            shared['team'][f'{job}_hard']['template'] = f'devloop_{job}'
        self.assertEqual(len(by_path(shared)), 141, 'a new setting: it was not in that file, so NOT_COMPARED needs it')
        shared['_about'] = 'v0'
        shipped = json.dumps(shared)
        shared.update(repo='other/repo', mine={'a': 'b9'})      # the file of this machine has another repo
        shared['limits']['max_changed_lines'], shared['cao']['session'] = 777, 'b9'
        shared['clones'].update({'reviewer_hard': 'b9', 'reviewer-hard': ''})    # both names, the new one as shipped
        shared['doc_tasks']['board_links'], shared['paca_receiver']['port'] = 0, 9890.0     # false and 9890 in TOML
        shared['team']['conductor']['effort'] = None        # TOML has none
        del shared['team']['developer']['effort']
        (self.kit / 'workplace.json').write_text(json.dumps(shared))
        self.refused(': cao.session, paca_receiver.port, clones.reviewer_hard, doc_tasks.board_links, '
                     'limits.max_changed_lines, team.conductor.effort, mine.a, team.developer.effort\n',
                     'delete workplace.json', '"effort": ""')
        (self.kit / 'workplace.json').write_text(shipped)       # as it was shipped it is no obstacle: it has an _about,
        self.convert()                                          # and so has this file of the machine
        for name in (NEW, BACKUP):
            (self.kit / name).unlink()
        for own in ({}, {'cao': {'session': '', 'group': []}}):     # and this one has none; empty was devloop's before
            self.old({'repo': 'acme/app', **own})
            self.convert()
            (self.kit / NEW).unlink()
            (self.kit / BACKUP).unlink()

    def test_the_check_names_an_old_file_that_is_left_over(self):
        self.convert()
        self.assertNotIn('left over', self.run_it('check', 1))      # the made-up values are no good settings
        for name in ('workplace.json', OLD):
            (self.kit / name).write_text('{"other": 1}')        # not read, or the check would name it as an error
        self.assertEqual([line.split(' is left over')[0] for line in self.run_it('check', 1).splitlines()
                          if 'left over' in line], ['WARN workplace.json', f'WARN {OLD}'])

    def test_the_order_and_the_comments_are_those_of_the_example(self):
        example = '# The head.\n\nb = 1  # beside b\na = ""\n\n# Above the table.\n[t]\n# above c\nc = ""  # beside c\n'
        settings = {'t': {'d': True, 'c': 'x' * 110}, 'new': {'e': []}, 'a': 'y', 'z': 2, 'b': 3}
        self.assertEqual(toml_text(settings, example),
                         'b = 3  # beside b\na = "y"\nz = 2\n\n# Above the table.\n[t]\n# above c\n# beside c\n'
                         f'c = "{"x" * 110}"\nd = true\n\n[new]\ne = []\n')


class TokenFileCheckTest(unittest.TestCase):
    """`devloop workplace check` looks at the mode of the file with CAO's token."""

    def setUp(self):
        self.kit = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.kit)
        shutil.copy(ROOT / 'workplace.toml', self.kit)
        self.token_file = self.kit / 'cao.env'
        self.token_file.write_text('CAO_AUTH_LOCAL_TOKEN=zq7\n')

    def check(self, variable='', **settings):
        """(the exit status, the lines with ERROR)"""
        (self.kit / NEW).write_text(toml_text({'cao': {'token_env_file': str(self.token_file), **settings}}))
        done = subprocess.run([sys.executable, ROOT / 'bin' / 'devloop', 'workplace', 'check'], text=True,
                              capture_output=True,
                              env=dict(os.environ, DEVLOOP_KIT=str(self.kit), CAO_AUTH_LOCAL_TOKEN=variable))
        self.assertEqual(done.stderr, '')
        return done.returncode, [line for line in done.stdout.splitlines() if line.startswith('ERROR ')]

    def test_a_file_open_to_group_or_others_is_an_error_and_keeps_its_mode(self):
        refused = ('ERROR cao.token_env_file cannot be read or is open to group or others; it needs mode 0600 and the '
                   'user who runs the kit as its owner')
        for mode in (0o640, 0o604, 0o040):      # the last one also its owner cannot read
            self.token_file.chmod(mode)
            for variable in ('', 'from the environment'):
                with self.subTest(oct(mode), variable=variable):
                    self.assertEqual(self.check(variable), (1, [refused]))
            code, (wrong, last) = self.check(api='no address')
            self.assertEqual((code, wrong.split(' must ')[0], last), (1, 'ERROR cao.api', refused))
            self.assertEqual(self.token_file.stat().st_mode & 0o777, mode)

    def test_nothing_is_said_of_a_private_file_or_of_one_that_is_not_there(self):
        self.token_file.chmod(0o600)
        self.assertEqual(self.check(), (0, []))
        self.assertEqual(self.check(token_env_file=str(self.kit / 'gone')), (0, []))

    def test_a_setting_that_is_no_text_has_only_the_error_of_its_own(self):
        code, errors = self.check(token_env_file=['x'])
        self.assertEqual((code, [line.split(' must ')[0] for line in errors]), (1, ['ERROR cao.token_env_file']))


class FullTestCommandsCheckTest(unittest.TestCase):
    """`devloop workplace check` checks the form of the list, and warns of a text that can never match."""

    def test_a_list_of_another_form_is_an_error_and_a_text_that_can_never_match_a_warning(self):
        kit = Path(self.enterContext(tempfile.TemporaryDirectory()))
        shutil.copy(ROOT / 'workplace.toml', kit)
        error = ('ERROR full_test_commands must be a list, each of it a text that is not empty '
                 '(workplace.local.toml)')
        first, second = (
            f'WARN full_test_commands number {number} can never match a command: it must be one command with all its '
            'words, without a cd before it, a pipe, a variable, or a pattern of file names that has no quotes'
            for number in (1, 2))
        for value, code, said in (
                ('["npm test"]', 0, []), ('["npm test", "a\\nb"]', 0, [second]),
                ('["cd app && npm test", "npm test | tail -5"]', 0, [first, second]),
                ('"npm test"', 1, [error]), ('["npm test", ""]', 1, [error]),
                ('["cd app && npm test", ""]', 1, [error])):
            (kit / NEW).write_text(f'full_test_commands = {value}\n')
            done = subprocess.run([sys.executable, ROOT / 'bin' / 'devloop', 'workplace', 'check'], text=True,
                                  capture_output=True, env={'DEVLOOP_KIT': str(kit), 'HOME': str(kit)})
            self.assertEqual((done.returncode, [line for line in done.stdout.splitlines()
                                                if line.startswith('ERROR') or 'full_test_commands' in line]),
                             (code, said), value)


class EmbeddingProviderCheckTest(unittest.TestCase):
    """`devloop workplace check` warns when ChunkHound is switched on without an embedding provider."""

    def check(self, settings='', enabled=True, **environment):
        """(the exit status, its last line, the lines about ChunkHound), with only this environment."""
        kit = Path(self.enterContext(tempfile.TemporaryDirectory()))
        shutil.copy(ROOT / 'workplace.toml', kit)
        (kit / NEW).write_text(f'{settings}\n[agent_tools]\nenabled = true\n'
                               f'[agent_tools.chunkhound]\nenabled = {str(enabled).lower()}\n')
        (kit / '.chunkhound.json').write_text(json.dumps({'embedding': {'api_key': KEY}}))      # its home is there too
        done = subprocess.run([sys.executable, ROOT / 'bin' / 'devloop', 'workplace', 'check'], text=True,
                              capture_output=True, env={'DEVLOOP_KIT': str(kit), 'HOME': str(kit), **environment})
        self.assertEqual(done.stderr, '')
        self.assertNotIn(KEY, done.stdout)
        *lines, last = done.stdout.splitlines()
        return done.returncode, last, [line for line in lines if 'ChunkHound' in line]

    def test_a_provider_that_is_missing_is_a_warning_and_no_error(self):
        for settings, code, word in (('', 0, 'OK errors=0'), ('owner_login = ""', 1, 'INVALID errors=1')):
            with self.subTest(settings):
                _, off, said = self.check(settings, enabled=False)
                self.assertEqual((off.split(' warnings=')[0], said), (word, []))
                count = int(off.split('=')[-1])
                code_with_it, last, (warning,) = self.check(settings)
                self.assertEqual((code_with_it, last), (code, f'{word} warnings={count + 1}'))
                self.assertRegex(warning, '^WARN this shell sees no embedding provider for ChunkHound .*; the agents '
                                 'may have another environment than the shell of this check$')
                self.assertEqual(self.check(settings, CHUNKHOUND_EMBEDDING__PROVIDER='openai',
                                            CHUNKHOUND_EMBEDDING__API_KEY=KEY), (code, off, []))

    def test_settings_that_do_not_say_who_has_chunkhound_have_only_their_own_error(self):
        code, last, said = self.check('clones = 5')
        self.assertEqual((code, last.split(' warnings=')[0], said), (1, 'INVALID errors=1', []))


def words_in(value):
    """Each text in what `names --json` prints, without the keys."""
    if isinstance(value, str):
        return {value}
    return set().union(*map(words_in, value.values() if isinstance(value, dict) else value))


class NamesTest(unittest.TestCase):
    """`devloop workplace names` of two kits on one machine."""

    def setUp(self):
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory()))

    def names(self, team_name, *options, code=0):
        """What it prints for the kit of this team. What is the team's own is made up, with its name in it."""
        kit = self.folder / f'kit-{team_name}'
        kit.mkdir(exist_ok=True)
        shutil.copy(ROOT / 'workplace.toml', kit)
        number = len(team_name)
        self.own = {'repo': f'acme/{team_name}-app', 'id': f'{number:08}-0000-4000-8000-000000000000',
                    'paca_key': f'/keys/{team_name}-paca', 'cao_token': f'/keys/{team_name}-cao'}
        (kit / NEW).write_text(toml_text({
            'repo': self.own['repo'], 'clones_folder': str(self.folder / 'work'),
            'cao': {'token_env_file': self.own['cao_token']},
            'paca': {'project_id': self.own['id'], 'key_file': self.own['paca_key'],
                     'accounts': {'conductor': self.own['id']}},
            'team': {'name': team_name}}))
        done = subprocess.run([sys.executable, ROOT / 'bin' / 'devloop', 'workplace', 'names', *options], text=True,
                              capture_output=True, env={'DEVLOOP_KIT': str(kit), 'HOME': str(self.folder)})
        self.assertEqual(done.returncode, code, done.stderr)
        for value in self.own.values():
            self.assertNotIn(value, done.stdout + done.stderr)
        return done.stdout or done.stderr

    def test_every_name_of_the_team_as_json(self):
        agents = {role: f'old-{role}' for role in (
            'conductor', 'developer', 'developer-hard', 'reviewer', 'reviewer-hard', 'filter', 'filter-hard')}
        names = list(agents.values())
        self.assertEqual(json.loads(self.names('old', '--json')), {
            'team': 'old',
            'agents': agents,
            'paca': {'accounts': [*names, 'old-analyst'], 'project': 'Old Team',
                     'roles': {'Board Write Permission': names[:1], 'Board Read Permission': names[1:]}},
            'cao': {'session': 'cao-old', 'group': ['old']},
            'programs': {'pr_watch': {'session': 'old-pr-watch', 'unit': 'old-pr-watch.service'},
                         'paca_receiver': {'session': 'old-paca-receiver', 'unit': 'old-paca-receiver.service'}},
            'folders': {'kit': str(self.folder / 'kit-old'),
                        'clones': {role: str(self.folder / 'work' / 'old' / role) for role in agents}},
        })

    def test_people_read_the_same_names(self):
        lines = self.names('old').splitlines()
        for line in ('team: old', '  developer-hard: old-developer-hard', '  project: Old Team',
                     '    Board Write Permission: old-conductor', '  session: cao-old', '  group: old',
                     '    unit: old-pr-watch.service', f"    filter: {self.folder / 'work' / 'old' / 'filter'}"):
            self.assertIn(line, lines)
        for word in words_in(json.loads(self.names('old', '--json'))):
            self.assertIn(word, '\n'.join(lines))

    def test_two_kits_that_differ_in_what_is_the_teams_own_share_no_name(self):
        one, other = (words_in(json.loads(self.names(team_name, '--json'))) for team_name in ('old', 'young'))
        self.assertEqual(len(one), len(other))
        self.assertEqual(one & other, set())

    def test_a_name_that_is_wrong_gives_no_names(self):
        self.assertIn('- team.name must be 2 to 12 small letters', self.names('Old', code=1))


if __name__ == '__main__':
    unittest.main()
