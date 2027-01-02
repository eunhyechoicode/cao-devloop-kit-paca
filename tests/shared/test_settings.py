"""The settings in TOML: the values that came from the code, how they are read, and what the check refuses."""
import ast
import os
import re
import shutil
import tempfile
import tomllib
import unittest
from pathlib import Path
from unittest import mock

from setup.update.toml_text import by_path, toml_text
from shared.kit_folder import KIT_FOLDER as ROOT
from shared.settings import MAY_BE_MISSING, SETTINGS, dotted, load, toml_name
from shared.settings_check import check_settings
from shared.team.roles import TeamRole

# A setting for which the code has a default of its own, the file, and the code's words before the default.
DEFAULTS = (
    ('cao.api', 'shared/cao/api.py', "'cao.api') or "),
    ('cao.api', 'commands/team.py', "'cao.api') or "),
    ('cao.token_env', 'shared/cao/token.py', "'cao.token_env') or "),
    ('cao.token_env', 'commands/team.py', "'cao.token_env') or "),
    ('cao.token_env', 'shared/fill_templates.py', "'cao.token_env') or "),
    ('doc_tasks.dir', 'shared/story/task_records_folders.py', "get('dir') or "),
)
# What stood in the code too, or only there, and what it was there.
WERE_IN_THE_CODE = {
    'limits.hard_lane_after_fixes': 2, 'limits.max_changed_lines': 1500, 'paca_receiver.read_error_limit': 3,
    'watch.interval_seconds': 300, 'watch.renotify_seconds': 1800, 'watch.poll_error_limit': 5,
    'watch.idle_no_report_seconds': 600, 'watch.processing_stall_seconds': 900}


class SettingsFilesTest(unittest.TestCase):
    def test_a_value_that_was_in_the_code_is_the_same_in_the_settings(self):
        shipped = tomllib.loads((ROOT / 'workplace.toml').read_text())
        self.assertEqual({setting: dotted(shipped, setting) for setting in WERE_IN_THE_CODE}, WERE_IN_THE_CODE)

    def test_the_defaults_in_the_code_are_the_shipped_values(self):
        shipped = tomllib.loads((ROOT / 'workplace.toml').read_text())
        for setting, file, words in DEFAULTS:
            default = re.search(re.escape(words) + r"('[^']*'|\d+|True|\[[^]]*\])", (ROOT / file).read_text())[1]
            self.assertEqual(ast.literal_eval(default), dotted(shipped, setting), (setting, file))

    def test_a_kit_with_only_the_old_file_stops_and_names_the_command(self):
        kit = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, kit)
        for name, there in (('workplace.json', 'are not here'), ('workplace.local.json', 'are not here'),
                            ('workplace.toml', 'only workplace.local.json')):   # the old files, then the new shared one
            (kit / name).write_text('mode = "act"' if name.endswith('toml') else '{"mode": "observe"}')
            with self.assertRaisesRegex(SystemExit, f'^configuration_error: .*{there}\n.*`bin/devloop workplace conv'):
                load(str(kit))
        (kit / 'workplace.local.toml').write_text('paused = true')
        self.assertEqual([load(str(kit))[name] for name in ('mode', 'paused')], ['act', True])     # only TOML is read


# A setting, values that are right and values that are not: each kind of row, and what is special about one setting.
VALUES = (
    ('repo', ['a/b'], ['a', 'a/b/c', 'https://example.com/a/b', '']),
    ('base_branch', ['x'], ['', '  ', 1]),
    ('mode', ['act', 'observe'], ['obsevre', 'Act', '', True]),
    ('paused', [True, False], ['false', '', 0, 1]),
    ('cao.api', ['http://127.0.0.1:65535', 'HTTP://a', 'Http://a', 'http://a/b@c', ''],
     ['127.0.0.1:9889', 'http://a:65536', 'http://b@a', 'http://b:c@a/']),
    ('cao.group', [[], ['a', 'b']], ['a', ['']]),
    ('clones_folder', ['/a', '~/a', ''], ['a', 1]),
    ('full_test_commands', [[], ['npm test', 'a\nb']], ['npm test', [''], ['npm test', ' \n']]),
    ('paca.url', ['https://a:65535'], ['https://a:65536', 'HTTPS://a', 'https://a/b@c']),
    ('paca.time_logging', [True, False], ['on', 1]),
    ('paca.custom_fields.estimated_cost', ['', 'story_cost_2'], ['Cost', 'story cost', 'story-cost', 1]),
    ('github_app.app_id', ['', '12', 12], [True, 1.5]),
    ('paca_receiver.port', [1, 65535], [0, 65536, 2 ** 63, 9890.0, True, '9890']),
    ('paca_receiver.address', ['0.0.0.1', '255.249.199.10'], ['256.0.0.1', '1.2.3', '01.2.3.4', '1.2.3.4\n']),
    ('merge_policy.default', ['auto'], ['never', '']),
    ('merge_policy.require_current_head', [True], [False, 'true']),
    ('merge_policy.approvers', [[], ['dana']], ['dana']),
    ('clones.filter', ['/a', '~/a', ''], ['a']),
    ('checks.ci', ['x', ''], [1]),
    ('checks.final', ['x'], ['']),
    ('agent_tools.semble.roles', [[], ['filter'], ['conductor']], ['filter']),
    ('agent_tools.chunkhound.roles', [[], *([role] for role in TeamRole), list(TeamRole)],
     ['filter', ['analyst']]),
    ('limits.pr_fix_rounds', [0, 2 ** 63 - 1, 2 ** 63], [-1, 1.0, '1']),
    ('limits.max_changed_lines', [1, 2 ** 63 - 1, 2 ** 63], [0, '1500']),
    ('limits.hard_lane_after_fixes', [1], [0]),
    ('team.name', ['devloop', 'a1', 'z' + 11 * '9'],
     ['', 'a', 'a' + 12 * 'b', 'Acme', 'acmE', '1a', 'a-b', 'a_b', 'a b', 'a.b', 'é1', 'aé', 'ab\n', 12, ['ab']]),
    ('team.filter.provider', ['claude_code', 'codex'], ['claude', '']),
    ('team.filter.effort', ['', 'max'], ['High', 'ultra', 1]),
    ('team.reviewer.effort', ['', 'ultra'], ['X-High']),
    ('watch.remind_seconds', [1, 3600], [0, 1.5, '3600']),
    ('watch.idle_team_seconds', [1, 600], [0, '600']),
    ('watch.no_progress_seconds', [1, 7200], [0, '7200']),
    ('watch.notify_webhook_file', ['', '/a', '~/a'], ['a', 'https://a/b', 1]),
    ('watch.notify_command', ['', 'a\nb'], [['a']]),
    ('watch.name', ['', 'a', '_a-B9', 59 * 'a', 'devloop_filter'], ['-a', 'a b', 'a.b', 'a:b', 'a\n', 60 * 'a']),
    ('paca_receiver.name', ['my-receiver', 'devloop_filter'], ['a:b']),
)


NEW_NAMES = {'devloop-conductor': 'conductor', 'devloop-developer': 'developer', 'devloop-reviewer': 'reviewer',
             'devloop-filter': 'filter', 'devloop-developer-hard': 'developer-hard',
             'devloop-reviewer-hard': 'reviewer-hard', 'devloop-filter-hard': 'filter-hard',
             'developer_hard': 'developer-hard', 'reviewer_hard': 'reviewer-hard', 'filter_hard': 'filter-hard'}


# The settings that follow from the team's name.
FROM_TEAM_NAME = ('cao.session', 'cao.group', 'watch.name', 'paca_receiver.name',
                  *(f'clones.{role}' for role in TeamRole))


class SettingsCheckTest(unittest.TestCase):
    def setUp(self):
        self.kit = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.kit)
        self.shared = (ROOT / 'workplace.toml').read_text()

    def load(self, local):
        """The settings of a machine that has these of its own."""
        (self.kit / 'workplace.toml').write_text(self.shared)
        (self.kit / 'workplace.local.toml').write_text(toml_text(local))
        return load(str(self.kit))

    def errors(self, local, board=True):
        """What the check says to these settings of a machine."""
        return check_settings(self.load(local), board)[0]

    def with_value(self, path, value):
        for key in reversed(path):
            value = {key: value}
        return self.errors(value)

    def test_the_table_and_the_shipped_file_have_the_same_settings_in_the_same_order(self):
        table, shipped = (list(by_path(settings)) for settings in (SETTINGS, tomllib.loads(self.shared)))
        self.assertEqual([path for path in table if path in shipped], shipped)
        self.assertEqual({path[-1] for path in table if path not in shipped}, set(MAY_BE_MISSING))
        self.assertEqual(self.errors({}), [])

    def test_what_is_empty_follows_from_the_teams_name_and_what_is_set_stays(self):
        def values(**local):
            cfg = self.load(local)
            return [dotted(cfg, name) for name in FROM_TEAM_NAME]
        old, home = {'name': 'old'}, os.path.expanduser('~')
        clones = [f'{home}/zq/old/{role}' for role in ('conductor', 'developer', 'developer-hard', 'reviewer',
                                                       'reviewer-hard', 'filter', 'filter-hard')]
        self.assertEqual(values(), ['devloop', ['devloop'], 'devloop-pr-watch', 'devloop-paca-receiver', *7 * ['']])
        self.assertEqual(values(team=old), ['old', ['old'], 'old-pr-watch', 'old-paca-receiver', *7 * ['']])
        self.assertEqual(values(team=old, clones_folder='~/zq'),
                         ['old', ['old'], 'old-pr-watch', 'old-paca-receiver', *clones])
        self.assertEqual(values(team=old, clones_folder='~/zq', clones={'conductor': '/zq/c'}, cao={'session': 'zq-s'},
                                watch={'name': 'zq-w'}),
                         ['zq-s', ['old'], 'zq-w', 'old-paca-receiver', '/zq/c', *clones[1:]])
        self.assertEqual(values(team=old, cao={'group': ['zq-1', 'zq-2']}, paca_receiver={'name': 'zq-r'}),
                         ['old', ['zq-1', 'zq-2'], 'old-pr-watch', 'zq-r', *7 * ['']])

    def test_a_workdir_gets_the_clone_that_follows_from_the_teams_name(self):
        team = self.load({'clones_folder': '/zq', 'clones': {'filter': '/zq/f'}, 'team': {
            'name': 'old', 'reviewer': {'workdir': '{clones.developer}/web'}}})['team']
        self.assertEqual([team[role]['workdir'] for role in ('developer', 'reviewer', 'filter', 'conductor')],
                         ['/zq/old/developer', '/zq/old/developer/web', '/zq/f', str(self.kit)])

    def test_a_value_set_by_hand_that_another_teams_name_gives_is_a_warning(self):
        def named(name, board=True, **local):
            errors, warnings = check_settings(self.load({'team': {'name': name}, **local}), board)
            self.assertEqual(errors, [])
            return [line.partition(': set by hand to what another team.name gives. ')[0].split(', ')
                    for line in warnings if 'team.name' in line]
        names = ['cao.session', 'cao.group', 'paca_receiver.name', 'watch.name', 'clones.developer']
        for name in ('devloop', 'cao'):         # cao- is also what the kit puts before a session
            by_hand = {'cao': {'session': name, 'group': [name]}, 'watch': {'name': f'{name}-pr-watch'},
                       'paca_receiver': {'name': f'{name}-paca-receiver'},
                       'clones': {'developer': f'/zq/{name}/developer'}}
            self.assertEqual(named('old', **by_hand), [names])
            self.assertEqual(named('old', board=False, **by_hand),
                             [[setting for setting in names if setting != 'paca_receiver.name']])
            self.assertEqual(named(name, **by_hand), [])
        self.assertEqual(named('old', clones_folder='/zq/devloop'), [])
        self.assertEqual(named('old', cao={'session': 'cao-devloop'}, clones={'filter': '/devloop/filter/'}),
                         [['cao.session', 'clones.filter']])
        self.assertEqual(named('old', cao={'session': 'my-devloop', 'group': ['old', 'devloop']},
                               watch={'name': 'my-watch'}, clones={'filter': '/zq/devloop/f'}), [])

    def test_time_logging_is_shipped_off(self):
        self.assertIs(tomllib.loads(self.shared)['paca']['time_logging'], False)

    def test_each_kind_of_value(self):
        for name, right, wrong in VALUES:
            for value in right:
                self.assertEqual(self.with_value(name.split('.'), value), [], (name, value))
            for value in wrong:
                line, = self.with_value(name.split('.'), value)
                self.assertRegex(line, rf'^{name} must be .+ \(workplace\.local\.toml\)$', value)
        self.assertEqual(self.with_value(['mode'], 'obsevre'),
                         ['mode must be "act" or "observe", not \'obsevre\' (workplace.local.toml)'])

    def test_a_value_of_a_wrong_type_stops_no_reading_and_is_never_repeated(self):
        """All settings get the value at once, then each table alone. Only a wrong mode or provider is shown."""
        def filled(rows):
            return {key: filled(row) if isinstance(row, dict) else value for key, row in rows.items()}
        tables = {path[:end] for path in by_path(SETTINGS) for end in range(1, len(path))}
        for value in ('zq7 /srv/zq7.key', 'https://zq7.example.com/?zq7', ['zq7'], 47117, 0.47117, True, {}):
            lines = self.errors(filled(SETTINGS))
            self.assertGreater(len(lines), 60)
            for line in lines + [line for path in tables if value != {} for line in self.with_value(path, value)]:
                shown = isinstance(value, str) and line.split()[0].rpartition('.')[2] in ('mode', 'provider')
                self.assertEqual(('zq7' in line, '47117' in line), (shown, False), line)

    def test_with_the_board_off_its_unknown_keys_are_named_and_its_wrong_values_are_not(self):
        paca = {'enabled': False, 'enabeld': True, 'url': 'x', 'mcp': {'runer': 'x', 'version': 'x'}}
        errors = self.errors({'paca': paca, 'paca_receiver': {'prot': 1, 'port': 'x'}}, board=False)
        self.assertEqual([line.partition(' is no setting of this kit')[0] for line in errors],
                         ['paca.enabeld', 'paca.mcp.runer', 'paca_receiver.prot'])

    def test_the_parts_are_checked_in_one_order(self):
        """Something is wrong in each part at once. The approvers and the efforts are compared only when each setting
        outside the board is right by itself."""
        one_id = '6d1f0c1e-0000-4000-8000-000000000001'
        wrong = {'paca_receiver': {'port': 0},
                 'paca': {'accounts': {'filter': one_id, 'analyst': one_id}, 'task_prefix': 'x', 'zq7': 1},
                 'team': {'filter': {'effort': 'x'}}, 'merge_policy': {'approvers': ['zq7[bot]']}}
        compared = ['merge_policy.approvers:', 'team.filter.effort']
        for board, of_the_board in ((True, ['paca.zq7', 'paca.task_prefix', 'paca_receiver.port',
                                            'paca.accounts.filter', 'paca.accounts.analyst']),
                                    (False, ['paca.zq7'])):
            for more, first in (({}, compared), ({'paused': 'x'}, ['paused'])):
                self.assertEqual([line.split()[0] for line in self.errors({**wrong, **more}, board)],
                                 first + of_the_board)
        with mock.patch.dict(os.environ, CLAUDE_CODE_EFFORT_LEVEL='high'):
            _, warnings = check_settings(load(str(self.kit)))
        self.assertEqual([line.split()[0] for line in warnings],
                         ['clones.conductor', 'paca', 'paca_receiver', 'CLAUDE_CODE_EFFORT_LEVEL'])

    def test_an_agents_old_name_stops_the_reading_and_the_new_one_and_the_command_are_named(self):
        def said(path, value):
            with self.assertRaises(SystemExit) as end:
                self.with_value(path, value)
            head, *lines, hint = end.exception.code.splitlines()
            self.assertEqual((head, hint), ('configuration_error:', 'hint: the command refuses while a Story is open: '
                                            'close that Story first, with the kit from before the update'))
            return lines
        line = '- {} is from an older kit: use {}; `bin/devloop workplace convert` changes it (workplace.local.toml)'
        for old, new in NEW_NAMES.items():
            for table, value in (('clones', '/zq7'), ('paca.members', ''), ('paca.accounts', ''), ('team', {})):
                self.assertEqual(said([*table.split('.'), old], value),
                                 [line.format(f'{table}.{old}', f'{table}.{new}')])
            for text in (f'{{clones.{old}}}/zq7', f'{{team.{old}.workdir}}/zq7'):
                self.assertEqual(said(('team', new, 'workdir'), text), [line.format(f'team.{new}.workdir: {old}', new)])
            line_of_template, = self.with_value(('team', new, 'template'), f"devloop_{new.replace('-', '_')}")
            self.assertEqual(line_of_template, f'team.{new}.template is from an older kit: use nothing in its place, '
                                               'delete it (workplace.local.toml)')
        self.assertEqual(said(('agent_tools', 'semble', 'roles'), ['filter', 'filter_hard', 'zq7', 'devloop-reviewer']),
                         [line.format(f'agent_tools.semble.roles: {old}', NEW_NAMES[old])
                          for old in ('filter_hard', 'devloop-reviewer')])
        self.assertEqual(said(['team'], {'filter_hard': {'profile': 'zq7'}, 'filter': {'profile': 'zq7'}}),
                         [line.format('team.filter_hard', 'team.filter-hard'),
                          line.format('team.<role>.profile', 'team.name')])

    def test_only_profiles_that_are_left_stop_the_reading_with_one_line_for_all_agents(self):
        for profiles in ({'filter': 'zq7'}, {'filter': 7}, {role: f'devloop-{role}' for role in TeamRole}):
            with self.assertRaises(SystemExit) as end:
                self.errors({'team': {role: {'profile': profile} for role, profile in profiles.items()}})
            self.assertEqual(end.exception.code, 'configuration_error: team.<role>.profile is from an older kit: use '
                             'team.name; `bin/devloop workplace convert` changes it (workplace.local.toml)')

    def test_a_key_that_is_missing_or_unknown_is_named_with_its_file(self):
        self.shared = re.sub('^(poll_error_limit|effort) = .*\n', '', self.shared, flags=re.M)
        self.assertEqual(self.errors({}),
                         ['watch.poll_error_limit is missing: it must be a whole number from 1 (workplace.toml)'])
        self.shared = (ROOT / 'workplace.toml').read_text().replace('url = ""', 'ulr = ""', 1)
        self.assertEqual([line.split(':')[0] for line in self.errors({})],
                         ['paca.ulr is no setting of this kit', 'paca.url is missing'])
        self.shared = (ROOT / 'workplace.toml').read_text()
        for path, known in ((('pausd',), 'repo, owner_login'), (('paca.url',), 'repo, owner_login'),
                            (('state_dir',), 'repo, owner_login'), (('paca', 'mcp', 'runer'), 'runner, package'),
                            (('clones', 'analyst'), 'conductor, developer, '),
                            (('team', 'filter', 'efort'), 'provider, '),
                            (('agent_tools', 'grepper'), 'enabled, semble')):
            line, = self.with_value(path, 'x')
            self.assertEqual(line.partition(known)[0], f'{toml_name(path)} is no setting of this kit: delete it, or '
                                                       'correct its name; known here: ')
            self.assertEqual(line.rpartition(' ')[2], '(workplace.local.toml)')
